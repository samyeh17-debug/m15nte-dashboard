"""
ocr_service.py — Gemini 純 OCR

職責:
- 把一張照片交給 Gemini,只做「逐字辨識」,回傳原始文字字串。
- 不分類、不摘要、不推論、不做 JSON 結構化。

設計原則(做法 A):
- 醫療判讀完全不在這裡。這裡只把「圖片上的字」變成「純文字」。
- prompt 只有一句核心指令,避免 Gemini 自作主張。
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Optional

from google import genai
from google.genai import types

from config import GEMINI_API_KEY, GEMINI_MODEL, get_logger

logger = get_logger("ocr")

# 唯一的 OCR 指令:逐字辨識,禁止任何判讀
OCR_PROMPT = (
    "請逐字辨識這張圖片上所有可見的文字,原封不動輸出。"
    "不要判斷、不要摘要、不要推論、不要翻譯、不要補充說明、不要做任何分類或結構化。"
    "看不清楚的字用「?」代替。若圖片完全沒有文字,只回傳空字串。"
)

_client: Optional[genai.Client] = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        if not GEMINI_API_KEY:
            raise RuntimeError("缺少 GEMINI_API_KEY,請先在 .env 設定。")
        _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


def ocr_image(image_path: Path) -> str:
    """
    對單張圖片做純 OCR,回傳辨識到的原始文字。

    失敗時 raise,由 pipeline 決定如何記錄/略過。
    """
    client = _get_client()

    image_path = Path(image_path)
    if not image_path.exists():
        raise FileNotFoundError(f"找不到圖片:{image_path}")

    mime_type, _ = mimetypes.guess_type(str(image_path))
    if mime_type is None:
        mime_type = "image/jpeg"

    data = image_path.read_bytes()

    logger.info("OCR 中(%s):%s", GEMINI_MODEL, image_path.name)
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[
            types.Part.from_bytes(data=data, mime_type=mime_type),
            OCR_PROMPT,
        ],
    )

    text = (response.text or "").strip()
    logger.info("OCR 完成:%s(%d 字)", image_path.name, len(text))
    return text
