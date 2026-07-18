"""
drive_service.py — Google Drive 確定性 IO

職責:
- OAuth 登入(credentials.json + token.json 快取)
- 掃描收件匣資料夾中「未處理」的照片
- 下載照片到本機工作台
- HEIC/HEIF 轉 JPG
- 把改好名的照片複製回雲端(已改名子資料夾)
- 把原始檔封存(移到已封存子資料夾)
- 刪除複本(去重時清理多餘檔案)

設計原則(做法 A):
- 這裡只做確定性檔案搬運,不含任何醫療判讀或檔名決策。
- 檔名由 Claude 在 temp/final/*.json 決定後傳進來,本模組照做。
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

from config import (
    ARCHIVE_SUBFOLDER_NAME,
    DOWNLOAD_DIR,
    DRIVE_ARCHIVE_FOLDER_ID,
    DRIVE_FOLDER_ID,
    DRIVE_RENAMED_FOLDER_ID,
    DRIVE_SCOPES,
    GOOGLE_CREDENTIALS_PATH,
    GOOGLE_TOKEN_PATH,
    HEIC_EXTENSIONS,
    HEIC_MIME_TYPES,
    IMAGE_MIME_PREFIX,
    RENAMED_SUBFOLDER_NAME,
    get_logger,
)

logger = get_logger("drive")


class DriveService:
    def __init__(self) -> None:
        self._service = None
        self._renamed_folder_id: Optional[str] = DRIVE_RENAMED_FOLDER_ID or None
        self._archive_folder_id: Optional[str] = DRIVE_ARCHIVE_FOLDER_ID or None

    # ------------------------------------------------------------------
    # 認證
    # ------------------------------------------------------------------
    def _authenticate(self) -> Credentials:
        creds: Optional[Credentials] = None
        if GOOGLE_TOKEN_PATH.exists():
            creds = Credentials.from_authorized_user_file(
                str(GOOGLE_TOKEN_PATH), DRIVE_SCOPES
            )

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                logger.info("重新整理過期的 token…")
                creds.refresh(Request())
            else:
                if not GOOGLE_CREDENTIALS_PATH.exists():
                    raise FileNotFoundError(
                        f"找不到 OAuth 憑證:{GOOGLE_CREDENTIALS_PATH}。"
                        "請到 Google Cloud Console 下載桌面應用程式 credentials.json。"
                    )
                logger.info("啟動 OAuth 授權流程(會開啟瀏覽器)…")
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(GOOGLE_CREDENTIALS_PATH), DRIVE_SCOPES
                )
                creds = flow.run_local_server(port=0)
            GOOGLE_TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
            logger.info("token 已快取:%s", GOOGLE_TOKEN_PATH)

        return creds

    @property
    def service(self):
        if self._service is None:
            creds = self._authenticate()
            self._service = build("drive", "v3", credentials=creds)
        return self._service

    # ------------------------------------------------------------------
    # 子資料夾管理
    # ------------------------------------------------------------------
    def _get_or_create_subfolder(self, parent_id: str, name: str) -> str:
        """在 parent 下找或建立同名子資料夾,回傳其 file_id。"""
        query = (
            f"'{parent_id}' in parents "
            f"and name = '{name}' "
            "and mimeType = 'application/vnd.google-apps.folder' "
            "and trashed = false"
        )
        res = (
            self.service.files()
            .list(q=query, fields="files(id, name)", pageSize=1)
            .execute()
        )
        files = res.get("files", [])
        if files:
            return files[0]["id"]

        metadata = {
            "name": name,
            "mimeType": "application/vnd.google-apps.folder",
            "parents": [parent_id],
        }
        folder = self.service.files().create(body=metadata, fields="id").execute()
        logger.info("建立子資料夾:%s (%s)", name, folder["id"])
        return folder["id"]

    def renamed_folder_id(self) -> str:
        if not self._renamed_folder_id:
            self._renamed_folder_id = self._get_or_create_subfolder(
                DRIVE_FOLDER_ID, RENAMED_SUBFOLDER_NAME
            )
        return self._renamed_folder_id

    def archive_folder_id(self) -> str:
        if not self._archive_folder_id:
            self._archive_folder_id = self._get_or_create_subfolder(
                DRIVE_FOLDER_ID, ARCHIVE_SUBFOLDER_NAME
            )
        return self._archive_folder_id

    # ------------------------------------------------------------------
    # 掃描
    # ------------------------------------------------------------------
    def list_new_photos(self, skip_file_ids: Optional[set[str]] = None) -> list[dict]:
        """
        列出收件匣資料夾「直接子層」中的照片(不含子資料夾),
        排除已處理過的 file_id。

        回傳 [{id, name, mimeType}, ...]
        """
        skip_file_ids = skip_file_ids or set()
        photos: list[dict] = []
        page_token: Optional[str] = None
        query = (
            f"'{DRIVE_FOLDER_ID}' in parents "
            f"and mimeType contains '{IMAGE_MIME_PREFIX}' "
            "and trashed = false"
        )

        while True:
            res = (
                self.service.files()
                .list(
                    q=query,
                    fields="nextPageToken, files(id, name, mimeType)",
                    pageSize=100,
                    pageToken=page_token,
                )
                .execute()
            )
            for f in res.get("files", []):
                if f["id"] in skip_file_ids:
                    continue
                photos.append(f)
            page_token = res.get("nextPageToken")
            if not page_token:
                break

        logger.info("收件匣新照片:%d 張", len(photos))
        return photos

    # ------------------------------------------------------------------
    # 下載 + 轉檔
    # ------------------------------------------------------------------
    def download(self, file_id: str, name: str) -> Path:
        """下載檔案到本機工作台,回傳本機路徑。"""
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        # 以 file_id 當前綴避免同名覆蓋
        safe_name = f"{file_id}__{name}"
        dest = DOWNLOAD_DIR / safe_name

        request = self.service.files().get_media(fileId=file_id)
        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        dest.write_bytes(buffer.getvalue())
        logger.info("下載完成:%s", dest.name)
        return dest

    @staticmethod
    def is_heic(path: Path, mime_type: Optional[str] = None) -> bool:
        if mime_type and mime_type.lower() in HEIC_MIME_TYPES:
            return True
        return path.suffix.lower() in HEIC_EXTENSIONS

    def convert_heic_to_jpg(self, path: Path) -> Path:
        """把 HEIC/HEIF 轉成 JPG,回傳新檔路徑(原檔保留)。"""
        from PIL import Image
        import pillow_heif

        pillow_heif.register_heif_opener()

        jpg_path = path.with_suffix(".jpg")
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.save(jpg_path, "JPEG", quality=95)
        logger.info("HEIC 轉檔:%s -> %s", path.name, jpg_path.name)
        return jpg_path

    def download_and_prepare(self, file_id: str, name: str, mime_type: str) -> dict:
        """
        下載 + 視需要轉檔。回傳:
        {original_path, ocr_path, converted (bool)}
        - original_path:下載下來的原始檔(HEIC 也保留)
        - ocr_path:要拿去做 OCR 的圖片(HEIC 會是轉出的 jpg)
        """
        original_path = self.download(file_id, name)
        if self.is_heic(original_path, mime_type):
            jpg_path = self.convert_heic_to_jpg(original_path)
            return {
                "original_path": original_path,
                "ocr_path": jpg_path,
                "converted": True,
            }
        return {
            "original_path": original_path,
            "ocr_path": original_path,
            "converted": False,
        }

    # ------------------------------------------------------------------
    # 複製改名 + 封存
    # ------------------------------------------------------------------
    def copy_renamed(self, source_file_id: str, new_name: str) -> str:
        """
        在雲端把原始檔複製一份、改成新檔名,放到「已改名」子資料夾。
        回傳新檔的 file_id。
        """
        target_folder = self.renamed_folder_id()
        body = {"name": new_name, "parents": [target_folder]}
        new_file = (
            self.service.files()
            .copy(fileId=source_file_id, body=body, fields="id, name")
            .execute()
        )
        logger.info("複製改名:-> %s (%s)", new_name, new_file["id"])
        return new_file["id"]

    def archive_original(self, file_id: str) -> None:
        """把原始檔從收件匣移到「已封存原始檔」子資料夾。"""
        archive_folder = self.archive_folder_id()
        meta = (
            self.service.files()
            .get(fileId=file_id, fields="parents")
            .execute()
        )
        previous_parents = ",".join(meta.get("parents", []))
        self.service.files().update(
            fileId=file_id,
            addParents=archive_folder,
            removeParents=previous_parents,
            fields="id, parents",
        ).execute()
        logger.info("封存原始檔:%s", file_id)

    def delete_file(self, file_id: str, permanent: bool = False) -> None:
        """
        刪除複本(去重清理用)。
        permanent=False 時丟到垃圾桶(可還原);True 時永久刪除。
        """
        if permanent:
            self.service.files().delete(fileId=file_id).execute()
            logger.info("永久刪除:%s", file_id)
        else:
            self.service.files().update(
                fileId=file_id, body={"trashed": True}
            ).execute()
            logger.info("移至垃圾桶:%s", file_id)

    def upload_local(self, local_path: Path, new_name: str) -> str:
        """
        (備用)把本機處理好的檔案上傳到「已改名」子資料夾。
        主流程用 copy_renamed(雲端直接複製,較省流量);
        當需要上傳「轉檔後的 JPG」而非原始 HEIC 時使用此函式。
        """
        target_folder = self.renamed_folder_id()
        media = MediaFileUpload(str(local_path), resumable=False)
        body = {"name": new_name, "parents": [target_folder]}
        new_file = (
            self.service.files()
            .create(body=body, media_body=media, fields="id, name")
            .execute()
        )
        logger.info("上傳改名檔:%s (%s)", new_name, new_file["id"])
        return new_file["id"]
