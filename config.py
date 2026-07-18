"""
config.py — 祈寶就醫照片整理系統的集中設定

職責:
- 定義本機工作台各資料夾路徑(全部為程式暫存,照片來源與封存都在 Google Drive)
- 讀取環境變數(Gemini API key、Drive 資料夾 ID、OAuth 憑證路徑)
- 提供統一的 logger

設計原則(做法 A):
- 本檔只放「確定性設定」,不含任何醫療判讀邏輯。
- 醫療分類、摘要、檔名決定由 Claude Code 在對話中主控,不寫死在程式。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # dotenv 尚未安裝時不阻擋 import
    pass


# --------------------------------------------------------------------------
# 路徑設定(本機工作台)
# --------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent

# 暫存工作區:下載、OCR 結果、待定案結果
TEMP_DIR = BASE_DIR / "temp"
DOWNLOAD_DIR = TEMP_DIR / "downloads"   # Drive 下載的原始/轉檔照片
OCR_DIR = TEMP_DIR / "ocr"              # prepare 階段輸出的 OCR 純文字結果 (json)
FINAL_DIR = TEMP_DIR / "final"          # Claude 定案後寫入的檔名/分類決定 (json)

# 永久資料
DATA_DIR = BASE_DIR / "data"
REGISTRY_PATH = DATA_DIR / "registry.json"   # Drive file_id 去重登記

# 日誌
LOG_DIR = BASE_DIR / "logs"
LOG_PATH = LOG_DIR / "system.log"


def ensure_dirs() -> None:
    """建立所有必要的本機資料夾(冪等)。"""
    for d in (TEMP_DIR, DOWNLOAD_DIR, OCR_DIR, FINAL_DIR, DATA_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------
# 環境變數
# --------------------------------------------------------------------------
# Gemini(只做純 OCR)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

# Google Drive 資料夾 ID
#   DRIVE_FOLDER_ID          = 收件匣(你只往這裡丟新照片:「祈寶就醫記錄」)
#   DRIVE_RENAMED_FOLDER_ID  = 已改名照片存放處(可留空,程式會自動建立子資料夾)
#   DRIVE_ARCHIVE_FOLDER_ID  = 原始檔封存處(可留空,程式會自動建立子資料夾)
DRIVE_FOLDER_ID = os.getenv("DRIVE_FOLDER_ID", "")
DRIVE_RENAMED_FOLDER_ID = os.getenv("DRIVE_RENAMED_FOLDER_ID", "")
DRIVE_ARCHIVE_FOLDER_ID = os.getenv("DRIVE_ARCHIVE_FOLDER_ID", "")

# 自動建立的子資料夾名稱(當上面兩個 ID 留空時使用)
RENAMED_SUBFOLDER_NAME = os.getenv("RENAMED_SUBFOLDER_NAME", "已改名")
ARCHIVE_SUBFOLDER_NAME = os.getenv("ARCHIVE_SUBFOLDER_NAME", "已封存原始檔")

# OAuth 憑證(桌面應用程式流程)
GOOGLE_CREDENTIALS_PATH = Path(
    os.getenv("GOOGLE_CREDENTIALS_PATH", str(BASE_DIR / "credentials.json"))
)
GOOGLE_TOKEN_PATH = Path(
    os.getenv("GOOGLE_TOKEN_PATH", str(BASE_DIR / "token.json"))
)

# Drive API 權限範圍:需讀寫(下載、複製、改名、移動封存)
DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]

# 視為照片的 MIME 前綴 / HEIC 判定
IMAGE_MIME_PREFIX = "image/"
HEIC_MIME_TYPES = {"image/heic", "image/heif"}
HEIC_EXTENSIONS = {".heic", ".heif"}


# --------------------------------------------------------------------------
# Logger
# --------------------------------------------------------------------------
def get_logger(name: str = "chibao") -> logging.Logger:
    """回傳設定好的 logger(同時輸出到 console 與 logs/system.log)。"""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    logger.addHandler(console)

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)
    except OSError:
        # 檔案系統唯讀等情況下,至少保留 console 輸出
        pass

    return logger


def validate_env(require_drive: bool = True, require_gemini: bool = True) -> list[str]:
    """檢查必要環境變數,回傳缺漏項目清單(空清單代表 OK)。"""
    missing: list[str] = []
    if require_gemini and not GEMINI_API_KEY:
        missing.append("GEMINI_API_KEY")
    if require_drive and not DRIVE_FOLDER_ID:
        missing.append("DRIVE_FOLDER_ID")
    if require_drive and not GOOGLE_CREDENTIALS_PATH.exists():
        missing.append(f"OAuth 憑證檔 {GOOGLE_CREDENTIALS_PATH}")
    return missing
