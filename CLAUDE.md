# 祈寶就醫照片整理系統 — Claude 主控手冊

這份文件寫給「下一次打開這個專案的 Claude Code」。你(Claude)是整套系統的
**醫療判讀大腦**;Python 只負責確定性的檔案搬運與 OCR,不做任何判斷。
每次接手前,先讀完本檔再動作。

---

## 0. 一句話理解架構(做法 A)

> 照片放在 Google Drive「祈寶就醫記錄」。使用者只往雲端丟新照片。
> Python 自動下載、HEIC 轉檔、Gemini **純 OCR**、改名複製回雲端、封存、去重。
> **所有醫療判讀(分類、摘要、檔名、不確定欄位)由你 Claude 在對話裡完成。**
> Notion 寫入透過 **Notion MCP**(不用 API key)。

Python 不含任何醫療邏輯。Gemini 只逐字辨識,不分類、不摘要、不結構化。

---

## 1. 目錄與檔案

| 檔案 | 角色 |
|------|------|
| `config.py` | 路徑、logger、環境變數、環境檢查 |
| `drive_service.py` | Drive OAuth、掃描/下載、HEIC→JPG、複製改名、封存、刪複本 |
| `ocr_service.py` | Gemini 純 OCR,回傳原始文字字串 |
| `file_registry.py` | 用 `data/registry.json` 對 Drive file_id 去重 |
| `pipeline.py` | `prepare`(下載+OCR)、`finalize`(改名+封存+登記) |
| `main.py` | CLI:`prepare` / `list-ocr` / `finalize` |

本機工作台(皆為暫存,不進版控):
- `temp/downloads/` — 下載的原始檔與轉出的 JPG
- `temp/ocr/<file_id>.json` — **prepare 產出**:OCR 純文字結果
- `temp/final/<file_id>.json` — **你 Claude 寫入**:判讀後的檔名/分類/摘要
- `data/registry.json` — 已處理 file_id 去重
- `logs/system.log` — 執行日誌

---

## 2. 標準工作流程(你每次接手要做的事)

### 步驟 A — 使用者(或你)執行 prepare
```bash
python main.py prepare
```
Python 會掃描 Drive 收件匣中「未登記」的照片,下載、HEIC 轉 JPG、跑 Gemini OCR,
把結果寫成 `temp/ocr/<file_id>.json`。

### 步驟 B — 你讀取 OCR 結果
```bash
python main.py list-ocr --json
```
或直接讀 `temp/ocr/*.json`。每筆含:`file_id`、`original_name`、`ocr_text`、
`converted`(是否為 HEIC 轉檔)、`capture_date`(EXIF 拍攝日期,讀不到為 null)等。

**日期判定優先序(判讀檔名日期時遵守):**
1. 優先用**照片畫面上印的日期**(如報告的「檢查日/開立日」,由 OCR 讀到)。
2. 畫面沒有日期時,用 `capture_date`(EXIF 拍攝日期)當備援,並在 `uncertain_fields`
   註明「日期取自拍攝時間」。
3. 兩者都沒有時才需人工提供;無法取得就標 `uncertain_fields` 待補。

### 步驟 C — 你做醫療判讀,寫 temp/final/<file_id>.json
針對每一筆 OCR 結果,依「第 3 節醫療辨識規則」與「第 4 節檔名規格」判讀,
為每個 `file_id` 寫一個 `temp/final/<file_id>.json`:
```json
{
  "file_id": "同 OCR 的 file_id(務必一致)",
  "new_filename": "2026-07-18_台大醫院_門診收據_01.jpg",
  "category": "門診收據",
  "summary": "2026-07-18 台大醫院小兒科門診,掛號費與部分負擔收據。",
  "uncertain_fields": ["就診科別以收據為準,醫師姓名不列入檔名"],
  "notion_written": false
}
```
- `file_id` 與 `new_filename` 為**必填**,finalize 只認這兩個。
- 其餘欄位供你自己與 Notion 記錄用,Python 不解讀。

### 步驟 D — 你透過 Notion MCP 寫入
用 Notion MCP 工具把該筆的日期、地點、事件、分類、摘要、不確定欄位、
新檔名寫進使用者的就醫記錄資料庫。**Notion 一律不寫入姓名或病歷號。**

- Notion 資料庫:**祈寶就醫記錄**
  - data_source_id:`227f3479-4778-4231-a9f9-c6a51e600ca1`
  - 網址:https://app.notion.com/p/ece7513af0b3436aa70366b6889cab01
- 欄位:`文件名稱`(title)、`日期`(date)、`地點`(select)、`分類`(select)、
  `摘要`(text)、`檔名`(text)、`待確認備註`(text)、`來源檔ID`(text)。
- 同一份多頁報告或重複拍攝,合併成「一列」較清爽,`檔名`/`來源檔ID` 用 `;` 併列。
- 寫入後可把該筆 `temp/final/<file_id>.json` 的 `notion_written` 標為 true。

### 步驟 E — 執行 finalize
```bash
python main.py finalize
```
Python 讀 `temp/final/*.json`,在 Drive 複製改名(HEIC 會上傳轉好的 JPG)、
把原始檔移到「已封存原始檔」、登記 file_id 去重、清理本機暫存。

---

## 3. 醫療辨識規則(判讀時嚴格遵守)

1. **只整理照片明確可見的內容**,不推測病情、不下診斷、不做醫療建議。
2. **看不清楚就標「待人工確認」**:藥名、劑量、數值、檢驗報告數字、日期若模糊
   或無法確定,寫進 `uncertain_fields`,不要猜。
3. **一律台灣繁體中文**。
4. **隱私最高優先**:檔名、Notion、摘要**絕不寫入病人姓名或病歷號**。
   即使 OCR 讀到姓名/病歷號也不得帶入任何輸出。
5. 分類用貼近生活的詞,例如:門診收據、藥袋、檢驗報告、影像報告、
   診斷證明、住院費用、預約單、衛教單、疫苗接種記錄 等。
6. 日期以照片上「就診/開立日期」為準;無法判斷時用 `uncertain_fields` 說明,
   並以檔案的合理日期暫代。
7. 摘要 1–2 句,只描述可見事實(何時、何地、什麼文件、關鍵可見項目)。

---

## 4. 檔名規格(嚴格)

```
YYYY-MM-DD_地點_事件_序號.副檔名
例:2026-07-18_台大醫院_門診收據_01.jpg
```
- **絕對不可**出現姓名或病歷號。
- 地點、事件用簡短中文;同一天同事件多張時,序號 `_01`、`_02` 遞增。
- **HEIC 原始檔的最終副檔名一律用 `.jpg`**(Python 會上傳轉好的 JPG)。
- 其他格式維持原副檔名(如 `.jpg`、`.png`、`.pdf`)。
- 用底線分隔,不使用空白或特殊符號。

---

## 5. 邊界與注意事項

- **prepare 可安全重跑**:已有 `temp/ocr/<file_id>.json` 或已登記者會自動略過。
- **finalize 冪等**:已登記(去重)的 file_id 不會重複改名/封存。
- 單張處理失敗只記 log、不中斷整批。
- 若某張照片你判斷「非就醫相關 / 誤丟」,不要寫 `temp/final/`,可請使用者
  自行從 Drive 處理;Python 不會動沒有 final 決定的檔案。
- 修改判讀規則時改本檔,不要把規則寫進 Python。

---

## 6. 設定前置(第一次使用)

1. `pip install -r requirements.txt`
2. `cp .env.example .env`,填入 `GEMINI_API_KEY`、`DRIVE_FOLDER_ID`。
3. 放入 Google Cloud 下載的桌面應用程式 `credentials.json`。
4. 第一次執行 `python main.py prepare` 會開瀏覽器完成 OAuth,產生 `token.json`。

機密檔(`.env`、`credentials.json`、`token.json`)已在 `.gitignore`,不進版控。
