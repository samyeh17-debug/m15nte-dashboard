"""
main.py — 祈寶就醫照片整理系統 CLI

子指令:
  prepare    掃描 Drive 收件匣 → 下載 → HEIC 轉檔 → Gemini 純 OCR
             (結果存 temp/ocr/*.json,接著交給 Claude 判讀)
  list-ocr   列出目前所有 OCR 結果(給 Claude 讀取判讀用)
  finalize   讀 temp/final/*.json → Drive 複製改名 + 封存 + 去重登記

典型流程:
  1) python main.py prepare
  2) (在 Claude Code 對話中)請 Claude 讀 temp/ocr/,依規則寫 temp/final/,並寫入 Notion
  3) python main.py finalize
"""

from __future__ import annotations

import argparse
import json
import sys

from config import get_logger, validate_env
from pipeline import finalize, list_ocr, prepare

logger = get_logger("main")


def cmd_prepare(_: argparse.Namespace) -> int:
    missing = validate_env(require_drive=True, require_gemini=True)
    if missing:
        logger.error("環境設定不完整,缺少:%s", "、".join(missing))
        return 1
    results = prepare()
    print(f"\n✅ prepare 完成:本次新增 {len(results)} 筆 OCR 結果。")
    for r in results:
        print(f"   • {r['original_name']}  ({len(r['ocr_text'])} 字)")
    if results:
        print("\n下一步:在 Claude Code 對話中請 Claude 讀 temp/ocr/ 判讀並寫 temp/final/。")
    return 0


def cmd_list_ocr(args: argparse.Namespace) -> int:
    items = list_ocr()
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0
    if not items:
        print("目前沒有 OCR 結果。請先執行:python main.py prepare")
        return 0
    print(f"共 {len(items)} 筆 OCR 結果:\n")
    for it in items:
        flag = "✔ 已定案" if it.get("_has_final") else "… 待判讀"
        cap = it.get("capture_date") or "無"
        print(f"[{flag}] {it['original_name']}  (file_id={it['file_id']})")
        print(f"        拍攝日期(EXIF): {cap}")
        preview = it["ocr_text"].replace("\n", " ")[:60]
        print(f"        OCR: {preview}{'…' if len(it['ocr_text']) > 60 else ''}\n")
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    missing = validate_env(require_drive=True, require_gemini=False)
    if missing:
        logger.error("環境設定不完整,缺少:%s", "、".join(missing))
        return 1
    done = finalize(cleanup=not args.keep)
    print(f"\n✅ finalize 完成:本次處理 {len(done)} 筆。")
    for d in done:
        print(f"   • {d['new_filename']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chibao",
        description="祈寶就醫照片整理系統",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_prepare = sub.add_parser("prepare", help="下載 + OCR(存 temp/ocr/)")
    p_prepare.set_defaults(func=cmd_prepare)

    p_list = sub.add_parser("list-ocr", help="列出 OCR 結果(給 Claude 判讀)")
    p_list.add_argument("--json", action="store_true", help="以 JSON 完整輸出")
    p_list.set_defaults(func=cmd_list_ocr)

    p_final = sub.add_parser("finalize", help="Drive 改名 + 封存 + 去重登記")
    p_final.add_argument(
        "--keep", action="store_true", help="保留本機暫存檔與 json(預設會清理)"
    )
    p_final.set_defaults(func=cmd_finalize)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
