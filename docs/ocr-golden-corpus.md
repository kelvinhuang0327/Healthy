# OCR golden corpus 與現況量測

## 目的

為報告 OCR 候選解析建立可重複量測的基礎：固定一組 golden 樣本，
每次 parser 變更都能量測 precision / recall / F1 是否退步，而不是只靠
個別案例測試猜測整體品質。

## 樣本政策（重要）

- Corpus 位於 `tests/fixtures/ocr_golden_corpus.json`，**只放合成
  （synthetic）或經匿名化審核的樣本，禁止放入真實健康報告或任何可識別
  個人的資料**。
- 每個 case 必須標註 `provenance`（`synthetic` 或 `anonymized`）；
  量測 script 會拒絕其他來源，並拒絕含 email 或 9 位以上連續數字
  （電話／病歷號形狀）的行，作為誤提交的護欄。
- 目前 37 個 case 全為合成資料，涵蓋英文（eng）與繁體中文（chi_tra）、
  alias、參考範圍、低信心與未知標籤拒絕、信心門檻邊界、中英文單空格
  表格（含多字 alias 與單空格未知／敘述行拒絕）、全形字元（NFKC）、
  全形／半形中英混合面板、全形單空格列與緊湊單位、中文 alias 與
  中文參考範圍標籤、方括號參考範圍（含空格與全形括號）、單位內
  斜線空格（`mg / dL`、`U / L`）、黑括號（`【】`）參考範圍、單位字母間
空格（`m g/dL`、`m g / d L`、`g/d L`、`m m o l/L`）、部分間隔單位
（`m Eq/L`、`m mol/L`、`m IU/L`、`m mol / L`、`mm ol/L`、
`mE q/L`、`mm ol / L`）、無斜線壓力單位間隔
（`k Pa`、`mm Hg`、`m mHg`）、波浪號參考範圍分隔符
（`65~99`、全形 `65～99`）、單字元不等號參考界
（`≤6.0`、`≥65`、中日韓變體 `≦`／`≧`）、破折號變體參考範圍分隔符
（en dash `65–99`、em dash `65 — 99`、minus sign `3.5−7.2`）、
波浪線參考範圍分隔符（`65〜99`、空格 `65 〜 99`）等版式。

## 量測方式

```bash
uv run python scripts/measure_ocr_golden_corpus.py --check-baseline
uv run python scripts/measure_ocr_golden_corpus.py --format json
```

每個 case 以模擬 OCR 輸出（文字行＋每行信心）餵入
`parse_extracted_text`（OCR provenance），與 `expected` 候選比對：

- **precision / recall / F1**：以（code, value）配對的候選為 true positive。
- **field_exact_rate**：true positive 中 unit 與 reference_range 也完全
  一致的比例（分母為 expected 候選數）。
- **exact_case_rate**：實際候選清單與 expected 完全一致的 case 比例。

注意：這是 **parser 層級**量測（模擬 OCR 文字），不是端到端 Tesseract
辨識準確率；真實影像 OCR 仍由既有合成 PDF／影像測試覆蓋。

## 現況 baseline（2026-12-11 量測）

| 指標 | 數值 |
|---|---|
| Cases | 37（exact 37，exact_case_rate 1.0000） |
| Expected / actual candidates | 118 / 118 |
| Precision | 1.0000 |
| Recall | 1.0000 |
| F1 | 1.0000 |
| Field exact rate | 1.0000 |

Phase 5 關閉了 Phase 4 的已知缺口：英文單空格表格列（如
`Glucose 92 mg/dL`）現在與中文相同，只在 exact known label 後接數字結果
時被接受，未知標籤與敘述行（如 `Glucose monitoring 92 mg/dL`）仍被拒絕。
對照數字：Phase 4 baseline 為 11 case、exact 10、precision 1.0000、
recall 0.9583、F1 0.9787；同一批 11 case 在修復後為 exact 11、F1 1.0000，
擴充 2 個合成 case（多字 alias／參考範圍、單空格拒絕護欄）後為
13 case 全 exact。Phase 6 再擴充 3 個合成邊界 case（全形／半形中英
混合面板、全形單空格列與緊湊單位、中文 alias 與中文參考範圍標籤）；
探測證實既有 NFKC 正規化已正確處理這些格式，無需修改 parser，
擴充後為 16 case、39 候選全 exact，F1 維持 1.0000。Phase 7 探測
方括號參考範圍與單位內空格，發現真缺口：`[65-99]` 參考範圍被丟棄、
`mg / dL` 單位被截斷為 `mg`。Parser（v9）改為接受 reference-shaped
方括號群組（`[H]` 等旗標不誤認為範圍）、正規化範圍內空格
（`[ 3.5 - 7.2 ]` → `3.5-7.2`、`[ < 6.5 ]` → `<6.5`），並折疊數值後
單位尾段的 letter-slash-letter 空格；新增 3 個合成 case（含中文／
全形括號與未知／敘述行拒絕護欄）後為 19 case、49 候選全 exact，
F1 維持 1.0000。Phase 8 探測單位字母間空格與黑括號邊界，選最小
切口黑括號：`【65-99】` 參考範圍先前被丟棄（NFKC 不折疊
U+3010/U+3011）。Parser（v10）只接受 reference-shaped 黑括號群組
（`【H】` 等旗標不誤認為範圍，範圍內空格同方括號正規化）；
新增 2 個合成 case（含中文列與旗標／未知／敘述行拒絕護欄）後為
21 case、56 候選全 exact，F1 維持 1.0000。Phase 9 關閉單位字母間
空格缺口：探測證實 `m g/dL` 單位被截斷為 `m`、`mg/d L` 截斷為
`mg/d`。Parser（v11）只折疊錨定於單位開頭或斜線後、有界（至多
4 個）的單字母 token 連續串，後續敘述字／旗標（如 `mg/dL high`、
`mg/dL H`）不被吞入單位；新增 2 個合成 case（含中文列與敘述／
未知拒絕護欄）後為 23 case、63 候選全 exact，F1 維持
1.0000。Phase 10 關閉部分間隔單位缺口：探測證實 `m Eq/L`、
`m mol/L` 單位被截斷為 `m`。Parser（v12）只在單字母前綴後的
有界（2–3 字母）段緊接斜線分母時折疊該前綴，敘述字（如
`92 m high`、`m Eq/L high`）不被吞入單位；新增 2 個合成 case
（含中文列與敘述／未知拒絕護欄）後為 25 case、70 候選全
exact，F1 維持 1.0000。Phase 11 關閉第一段非單字母的部分間隔
單位缺口：探測證實 `mm ol/L` 單位被截斷為 `mm`、`mE q/L` 截斷
為 `mE`。Parser（v13）把 Phase 10 規則放寬為有界兩段（第一段
1–2 字母、第二段 1–3 字母），仍只在第二段緊接斜線分母時折疊，
無分母的敘述字（如 `92 mm high`、`92 mg daily`）不被吞入單位；
新增 2 個合成 case（含中文列與敘述／未知拒絕護欄）後為上表
27 case、78 候選全 exact，F1 維持 1.0000。Phase 12 關閉無斜線
壓力單位間隔缺口：探測證實 `k Pa` 單位被截斷為 `k`、`mm Hg`
截斷為 `mm`、`m mHg` 截斷為 `m`。Parser（v14）只折疊大小寫敏感
白名單的精確分段拼法（`k Pa`、`mm Hg`、`m mHg`），小寫或敘述字
（如 `k pa`、`92 k high`、`92 mm high`）不被吞入單位；新增 2 個
合成 case（含中文列與敘述／未知拒絕護欄）後為 29 case、86
候選全 exact，F1 維持 1.0000。Phase 13 關閉波浪號參考範圍
分隔符缺口：探測證實 `65~99`／全形 `65～99`（NFKC 折疊為 `~`）
在方括號、圓括號、黑括號與標籤形式下參考範圍皆被丟棄。
Parser（v15）只接受兩數值界之間的波浪號並正規化為連字號形式
（`65~99` → `65-99`），單獨前／後綴波浪號（`[~99]`、`[65~]`，
近似標記）不誤認為範圍；新增 2 個合成 case（含中文列與
單獨波浪號／未知／敘述拒絕護欄）後為 31 case、94 候選
全 exact，F1 維持 1.0000。Phase 14 關閉單字元不等號參考界
缺口：探測證實 `≤6.0`／`≥65`／`≦7.0`（NFKC 不折疊這些字元）
在圓括號、方括號、黑括號與標籤形式下參考範圍皆被丟棄。
Parser（v16）把 `≤`／`≦` 與 `≥`／`≧` 正規化為 ASCII
`<=`／`>=` 形式（含空格 `≤ 99` → `<=99`），無數值界的單獨
字元（`[≤]`、`[≤high]`）不誤認為範圍；新增 2 個合成 case
（含中文列與單獨字元／未知／敘述拒絕護欄）後為 33 case、
102 候選全 exact，F1 維持 1.0000。Phase 15 關閉破折號變體
參考範圍分隔符缺口：探測證實 en dash `65–99` 先前以非正規化
字串保留、em dash `65 — 99` 與 minus sign `3.5−7.2`（NFKC
皆不折疊）在圓括號、方括號、黑括號與標籤形式下參考範圍皆被
丟棄。Parser（v17）只接受兩數值界之間的破折號變體並正規化
為連字號形式（`65–99` → `65-99`），單獨前／後綴破折號
（`[–99]`、`[65–high]`）不誤認為範圍；新增 2 個合成 case
（含中文列與單獨破折號／未知／敘述拒絕護欄）後為 35 case、
110 候選全 exact，F1 維持 1.0000。Phase 16 關閉波浪線
（U+301C）參考範圍分隔符缺口：探測證實 `65〜99`／`65 〜 99`
（NFKC 不折疊 U+301C，與全形波浪號 `～` 不同）在圓括號、
方括號、黑括號與標籤形式下參考範圍皆被丟棄。Parser（v18）
只接受兩數值界之間的波浪線並正規化為連字號形式
（`65〜99` → `65-99`），單獨前／後綴波浪線（`[〜99]`、
`[65〜high]`）不誤認為範圍；新增 2 個合成 case（含中文列與
單獨波浪線／未知／敘述拒絕護欄）後為上表 37 case、
118 候選全 exact，F1 維持 1.0000。仍未涵蓋：白名單外無斜線的部分
間隔單位（如 `m Eq` 無分母、與敘述字不可區分）與緊跟間隔單位後
的單字母旗標（與單位字母本身不可區分）。

## 變更規則

- Parser 或 corpus 變更後執行 `--check-baseline`；指標有任何變化
  （含改善）都會失敗，必須在同一 PR 內刻意更新 `baseline` 並說明原因。
- 新增 case 時優先補版式／語言覆蓋缺口，並維持合成資料政策。
- 相關測試：`tests/api/test_ocr_golden_corpus.py`（baseline 一致性、
  合成資料護欄、英文單空格缺口已關閉、全形／混合邊界、方括號參考
  範圍與單位斜線空格、黑括號參考範圍、單位字母間空格、部分間隔
  單位（含第一段非單字母）、無斜線壓力單位間隔、波浪號參考範圍
  分隔符、單字元不等號參考界、破折號變體參考範圍分隔符、
  波浪線參考範圍分隔符 case exact）。
