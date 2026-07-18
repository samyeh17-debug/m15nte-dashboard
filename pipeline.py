"""
pipeline.py — 兩階段處理流程

階段一 prepare(純確定性 IO,Python 全自動):
  掃描 Drive 收件匣 → 下載 → HEIC 轉 JPG → Gemini 純 OCR
  → 把 OCR 結果存到 temp/ocr/<file_id>.json

  ── 中間交給 Claude Code ──
  Claude 讀 temp/ocr/*.json,依醫療辨識規則決定「分類 / 摘要 / 檔名 /
  不確定欄位」,寫回 temp/final/<file_id>.json,並透過 Notion MCP 寫入。

階段二 finalize(純確定性 IO,Python 全自動):
  讀 temp/final/*.json → 在 Drive 複製改名(HEIC 改上傳轉好的 JPG)
  → 封存原始檔 → 登記 file_id 去重 → 清理本機暫存。

設計原則(做法 A):Python 不做任何醫療判讀;判讀成果從 temp/final/ 讀進來照做。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from config import FINAL_DIR, OCR_DIR, ensure_dirs, get_logger
from drive_service import DriveService
from exif_util import get_capture_date
from file_registry import FileRegistry
from ocr_service import ocr_image

logger = get_logger("pipeline")


def _ocr_json_path(file_id: str) -> Path:
    return OCR_DIR / f"{file_id}.json"


def _final_json_path(file_id: str) -> Path:
    return FINAL_DIR / f"{file_id}.json"


# --------------------------------------------------------------------------
# 階段一:prepare
# --------------------------------------------------------------------------
def prepare() -> list[dict[str, Any]]:
    """下載 + OCR,產出 temp/ocr/*.json。回傳本次處理的摘要清單。"""
    ensure_dirs()
    registry = FileRegistry()
    drive = DriveService()

    processed_ids = set(registry.all().keys())
    photos = drive.list_new_photos(skip_file_ids=processed_ids)

    results: list[dict[str, Any]] = []
    for photo in photos:
        file_id = photo["id"]
        name = photo["name"]
        mime_type = photo.get("mimeType", "")

        # 已有 OCR 結果就不重複(prepare 可安全重跑)
        if _ocr_json_path(file_id).exists():
            logger.info("略過(已有 OCR):%s", name)
            continue

        try:
            prep = drive.download_and_prepare(file_id, name, mime_type)
            # 從原始檔(HEIC 也保有 EXIF)讀拍攝日期,供無「畫面日期」時當備援
            capture_date = get_capture_date(Path(prep["original_path"]))
            text = ocr_image(prep["ocr_path"])
        except Exception as exc:  # noqa: BLE001 - 單張失敗不阻斷整批
            logger.error("prepare 失敗:%s(%s)", name, exc)
            continue

        record = {
            "file_id": file_id,
            "original_name": name,
            "mime_type": mime_type,
            "converted": prep["converted"],
            "capture_date": capture_date,   # EXIF 拍攝日期(YYYY-MM-DD),讀不到為 null
            "original_path": str(prep["original_path"]),
            "ocr_path": str(prep["ocr_path"]),
            "ocr_text": text,
            "prepared_at": datetime.now().isoformat(timespec="seconds"),
        }
        _ocr_json_path(file_id).write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info("OCR 結果已存:temp/ocr/%s.json", file_id)
        results.append(record)

    logger.info("prepare 完成:本次新增 %d 筆 OCR 結果", len(results))
    return results


# --------------------------------------------------------------------------
# list-ocr:給 Claude 看的清單
# --------------------------------------------------------------------------
def list_ocr() -> list[dict[str, Any]]:
    """列出所有 temp/ocr/*.json(尚未 finalize 的可交給 Claude 判讀)。"""
    ensure_dirs()
    items: list[dict[str, Any]] = []
    for path in sorted(OCR_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        data["_has_final"] = _final_json_path(data["file_id"]).exists()
        items.append(data)
    return items


# --------------------------------------------------------------------------
# 階段二:finalize
# --------------------------------------------------------------------------
def _load_final(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.error("final json 讀取失敗:%s(%s)", path.name, exc)
        return None
    if not data.get("file_id") or not data.get("new_filename"):
        logger.error("final json 缺少 file_id 或 new_filename:%s", path.name)
        return None
    return data


def finalize(cleanup: bool = True) -> list[dict[str, Any]]:
    """
    讀 temp/final/*.json,執行 Drive 複製改名 + 封存 + 去重登記。
    回傳本次完成的清單。
    """
    ensure_dirs()
    registry = FileRegistry()
    drive = DriveService()

    done: list[dict[str, Any]] = []
    for final_path in sorted(FINAL_DIR.glob("*.json")):
        final = _load_final(final_path)
        if final is None:
            continue

        file_id = final["file_id"]
        new_name = final["new_filename"]

        if registry.is_processed(file_id):
            logger.info("略過(已登記):%s", new_name)
            continue

        ocr_path = _ocr_json_path(file_id)
        ocr = (
            json.loads(ocr_path.read_text(encoding="utf-8"))
            if ocr_path.exists()
            else {}
        )

        try:
            # HEIC 原始檔:上傳「轉好的 JPG」並改名;其餘直接雲端複製改名
            if ocr.get("converted") and ocr.get("ocr_path"):
                jpg_local = Path(ocr["ocr_path"])
                if not jpg_local.exists():
                    logger.error("找不到轉檔後 JPG,略過:%s", new_name)
                    continue
                renamed_id = drive.upload_local(jpg_local, new_name)
            else:
                renamed_id = drive.copy_renamed(file_id, new_name)

            # 封存原始檔
            drive.archive_original(file_id)

            # 去重登記
            registry.register(
                file_id=file_id,
                original_name=ocr.get("original_name", final.get("original_name", "")),
                new_filename=new_name,
                renamed_file_id=renamed_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("finalize 失敗:%s(%s)", new_name, exc)
            continue

        done.append({"file_id": file_id, "new_filename": new_name, "renamed_id": renamed_id})

        # 清理本機暫存與已用掉的 json
        if cleanup:
            _cleanup_local(ocr)
            ocr_path.unlink(missing_ok=True)
            final_path.unlink(missing_ok=True)

    logger.info("finalize 完成:本次 %d 筆", len(done))
    return done


def _cleanup_local(ocr: dict[str, Any]) -> None:
    for key in ("original_path", "ocr_path"):
        p = ocr.get(key)
        if p:
            Path(p).unlink(missing_ok=True)
