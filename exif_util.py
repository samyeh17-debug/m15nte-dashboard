"""
exif_util.py — 從照片 EXIF 讀取拍攝日期

職責:
- 讀出照片檔案(JPG / HEIC)裡記錄的「拍攝日期」(EXIF DateTimeOriginal)。
- 供 pipeline 在照片畫面上「沒有印日期」時,自動以拍攝日當作日期依據。

設計原則(做法 A):
- 只做確定性的中繼資料讀取,不做任何醫療判讀。
- 讀不到就回傳 None,由 Claude 判讀時決定如何處理(例如標「待人工確認」)。
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from config import get_logger

logger = get_logger("exif")

# EXIF 標籤代碼
_TAG_DATETIME_ORIGINAL = 36867   # DateTimeOriginal(拍攝當下)
_TAG_DATETIME_DIGITIZED = 36868  # DateTimeDigitized(數位化時間)
_TAG_DATETIME = 306              # DateTime(檔案時間)
_EXIF_IFD = 0x8769               # Exif 子 IFD


def _normalize(raw: object) -> Optional[str]:
    """把 EXIF 的 'YYYY:MM:DD HH:MM:SS' 轉成 'YYYY-MM-DD';格式不符回 None。"""
    if not raw:
        return None
    date_part = str(raw).strip().split(" ")[0]
    date_part = date_part.replace(":", "-").replace("/", "-")
    parts = date_part.split("-")
    if len(parts) < 3 or len(parts[0]) != 4 or not parts[0].isdigit():
        return None
    y, m, d = parts[0], parts[1].zfill(2), parts[2].zfill(2)
    if not (m.isdigit() and d.isdigit()):
        return None
    return f"{y}-{m}-{d}"


def get_capture_date(path: Path) -> Optional[str]:
    """
    回傳照片的拍攝日期字串 'YYYY-MM-DD',讀不到則回 None。
    支援 JPG 與 HEIC(iPhone 的 HEIC 通常都有 EXIF)。
    """
    try:
        from PIL import Image
        import pillow_heif

        pillow_heif.register_heif_opener()

        with Image.open(path) as im:
            exif = im.getexif()
            if not exif:
                return None

            candidates: list[object] = []
            try:
                sub = exif.get_ifd(_EXIF_IFD)
                candidates.append(sub.get(_TAG_DATETIME_ORIGINAL))
                candidates.append(sub.get(_TAG_DATETIME_DIGITIZED))
            except Exception:  # noqa: BLE001 - 部分檔案無 Exif 子 IFD
                pass
            candidates.append(exif.get(_TAG_DATETIME))

            for c in candidates:
                normalized = _normalize(c)
                if normalized:
                    logger.info("EXIF 拍攝日期:%s -> %s", Path(path).name, normalized)
                    return normalized
    except Exception as exc:  # noqa: BLE001 - 讀不到就當作沒有,不阻斷流程
        logger.info("讀不到 EXIF 日期(%s):%s", Path(path).name, exc)
    return None
