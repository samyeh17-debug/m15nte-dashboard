"""
file_registry.py — 用 JSON 檔做 Drive file_id 去重

職責:
- 記錄「已完整處理過」的 Drive 原始檔 file_id,避免 prepare 階段重複下載/OCR。
- 只在 finalize 完成(改名複製 + 封存)後才登記,確保去重與實際處理一致。

資料格式(registry.json):
{
  "<drive_file_id>": {
      "original_name": "IMG_1234.HEIC",
      "new_filename": "2026-07-18_台大醫院_門診收據_01.jpg",
      "renamed_file_id": "...",
      "processed_at": "2026-07-18T10:30:00"
  },
  ...
}
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from config import REGISTRY_PATH, get_logger

logger = get_logger("registry")


class FileRegistry:
    def __init__(self, path: Path = REGISTRY_PATH) -> None:
        self.path = path
        self._data: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("registry 讀取失敗(視為空):%s", exc)
                self._data = {}
        else:
            self._data = {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def is_processed(self, file_id: str) -> bool:
        """該 Drive 原始檔是否已處理完成。"""
        return file_id in self._data

    def register(
        self,
        file_id: str,
        original_name: str,
        new_filename: str,
        renamed_file_id: Optional[str] = None,
    ) -> None:
        """登記一筆已完成處理的檔案。"""
        self._data[file_id] = {
            "original_name": original_name,
            "new_filename": new_filename,
            "renamed_file_id": renamed_file_id,
            "processed_at": datetime.now().isoformat(timespec="seconds"),
        }
        self._save()
        logger.info("登記完成:%s -> %s", original_name, new_filename)

    def get(self, file_id: str) -> Optional[dict[str, Any]]:
        return self._data.get(file_id)

    def all(self) -> dict[str, dict[str, Any]]:
        return dict(self._data)

    def count(self) -> int:
        return len(self._data)
