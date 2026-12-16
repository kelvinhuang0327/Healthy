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
  量測 script 會拒絕其他來源。`anonymized` 還必須附非空的
  `anonymization_review`（記錄審核者與去識別方式），否則拒絕——合成
  資料仍是預設，匿名化是需留痕的例外。護欄同時掃描 case 的所有欄位
  （id、lines、expected、註記），拒絕 email、9 位以上連續數字
  （電話／病歷號形狀）、台灣身分證字號形狀（`A123456789`）與分隔式
  手機號碼（`0912-345-678`），作為誤提交的護欄；`language` 只接受
  `eng`／`chi_tra`。
- 目前 50 個 case 全為合成資料，涵蓋英文（eng）與繁體中文（chi_tra）、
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
波浪線參考範圍分隔符（`65〜99`、空格 `65 〜 99`）、中文「至」
參考範圍分隔符（`65至99`、空格 `65 至 99`）、中文「到」
參考範圍分隔符（`65到99`、空格 `65 到 99`）、龜甲括號
（`〔〕`）參考範圍、雙書名號（`《》`）參考範圍、分隔符／緊湊版式
（全形冒號、等號、無空格冒號、緊湊單位與百分比）、H／L／↑／`(H)`
旗標與標籤／單位大小寫變體、中文血脂面板與表格標頭拒絕、頁首
（Source／Report Date／Page）拒絕，以及一個刻意記錄的 known-gap
case（管線分隔與編號列表列不被接受、tab 分隔的裸參考範圍被丟棄）
等版式。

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
辨識準確率。端到端量測是另一支 script（見下節），兩者的 F1 量的是
不同的東西，**分列呈現、不可平均或互相替代**。

## 端到端 Tesseract 量測（H3，與 parser F1 分列）

```bash
uv run python scripts/measure_ocr_e2e_tesseract.py --format json
uv run python scripts/measure_ocr_e2e_tesseract.py --output ocr-e2e-report.json
```

把 3 個合成面板（eng、chi_tra+eng、中英混合，各 3 個預期候選）渲染成
影像，經真實 Tesseract（與報告匯入相同的擷取路徑）辨識後再 parse，
以與 corpus 相同的候選配對規則計算 precision／recall／F1、
field_exact_rate 與每面板平均行信心。JSON 輸出以
`measurement_level: end_to_end_tesseract` 標記，parser 層 baseline 只放在
分開的 `parser_level_reference` 欄位對照。工具（tesseract binary、
eng／chi_tra 模型、CJK 字型）缺一即 exit 2 明確失敗，不假裝量測。

CI 產出：既有 CI 已安裝 tesseract＋chi_tra＋fonts-noto-cjk 並跑
`make api-test`，`tests/api/test_ocr_e2e_tesseract.py` 在 CI
（`HEALTHY_REQUIRE_CI_OCR_FIXTURES=true`）缺工具時 fail 而非 skip，
量測結果寫入 JSON 報告並 append 到 `$GITHUB_STEP_SUMMARY`，在 run
頁面直接可見，無需修改 workflow。端到端 F1 下限 0.75 是迴歸地板
（合成面板在 fixture 尺寸下應近乎完美），不是目標值；只能依 CI
實測刻意調高，不可為讓紅燈變綠而調低。本機無 tesseract 時此測試
skip，端到端數字以 CI 產出為準，不在本文件預填未量測的數字。

## 現況 baseline（2026-12-16 量測，parser 層級）

本表與 `tests/fixtures/ocr_golden_corpus.json` 的 `baseline` 同步，
對應 `PARSER_VERSION = "report-intake-parser-v23"`（PR #84 合併）；
文件數字若與 corpus `baseline` 不一致，以 corpus 為準並修正本文件。
歷史對照（Phase 4、F1 0.9787）見下方說明，不是現況。

| 指標 | 數值 |
|---|---|
| Cases | 50（exact 49，exact_case_rate 0.9800） |
| Expected / actual candidates | 173 / 171 |
| Precision | 1.0000 |
| Recall | 0.9884 |
| F1 | 0.9942 |
| Field exact rate | 0.9827 |

H2 擴充（45→50 case、150→173 預期候選）：新增 4 個 exact 版式 case
（分隔符／緊湊、旗標與大小寫、中文血脂面板與標頭拒絕、頁首拒絕與
中文面板）與 1 個刻意記錄的 known-gap case
（`known-gap-table-separators`：管線分隔列與編號列表列不被接受、
tab 分隔裸參考範圍被丟棄，3 個預期候選僅 1 個 parse 成功且非
field-exact）。Recall／F1 低於 1.0 是**分母擴大後如實量測的缺口**，
不是迴歸：原 45 case 仍全 exact。關閉此缺口需要刻意的 parser 變更
與獨立審查，屆時同步更新 baseline 與對應測試。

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
新增 2 個合成 case（含中文列與敘述／未知拒絕護欄）後為當時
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
單獨波浪線／未知／敘述拒絕護欄）後為 37 case、
118 候選全 exact，F1 維持 1.0000。Phase 17 關閉中文「至」
參考範圍分隔符缺口：探測證實 `65至99`／`65 至 99`
在圓括號、方括號、黑括號與標籤形式下參考範圍皆被丟棄。
Parser（v19）只接受兩數值界之間的「至」並正規化為連字號形式
（`65至99` → `65-99`），單獨前／後綴「至」（`[至99]`、
`[65至high]`）不誤認為範圍；新增 2 個合成 case（含中文列與
單獨「至」／未知／敘述拒絕護欄）後為 39 case、
126 候選全 exact，F1 維持 1.0000。Phase 18 關閉中文「到」
參考範圍分隔符缺口：探測證實 `65到99`／`65 到 99`
在圓括號、方括號、黑括號與標籤形式下參考範圍皆被丟棄。
Parser（v20）只接受兩數值界之間的「到」並正規化為連字號形式
（`65到99` → `65-99`，與「至」同規則），單獨前／後綴「到」
（`[到99]`、`[65到high]`）不誤認為範圍；新增 2 個合成 case
（含中文列與單獨「到」／未知／敘述拒絕護欄）後為 41 case、
134 候選全 exact，F1 維持 1.0000。Phase 19 關閉龜甲括號
參考範圍缺口：探測證實 `〔65-99〕`（U+3014/U+3015，NFKC
不折疊）參考範圍被丟棄。Parser（v21）只接受 reference-shaped
龜甲括號群組（`〔H〕` 等旗標不誤認為範圍，範圍內空格同方括號
正規化，與黑括號同規則）；新增 2 個合成 case（含中文列與
旗標／未知／敘述拒絕護欄）後為 43 case、142 候選全
exact，F1 維持 1.0000。Phase 20（以最新 main 重做）關閉雙書名號
參考範圍缺口：main parser v22 的括號表無雙書名號，探測證實
`《65-99》`（U+300A/U+300B，NFKC 不折疊）參考範圍被丟棄。
Parser（v23）在括號表新增 `《》`，只接受 reference-shaped
雙書名號群組（`《H》` 等旗標不誤認為範圍，範圍內空格同方括號
正規化，與龜甲括號同規則）；新增 2 個合成 case（含中文列與
旗標／未知／敘述拒絕護欄）後為當時 45 case、150 候選全
exact，F1 維持 1.0000。仍未涵蓋：白名單外無斜線的部分
間隔單位（如 `m Eq` 無分母、與敘述字不可區分）與緊跟間隔單位後
的單字母旗標（與單位字母本身不可區分）。

## 變更規則

- Parser 或 corpus 變更後執行 `--check-baseline`；指標有任何變化
  （含改善）都會失敗，必須在同一 PR 內刻意更新 `baseline` 並說明原因。
- 新增 case 時優先補版式／語言覆蓋缺口，並維持合成資料政策。
- 相關測試：`tests/api/test_ocr_golden_corpus.py`（baseline 一致性、
  合成資料與 provenance 護欄、英文單空格缺口已關閉、歷代版式 case
  exact、H2 版式 case exact 與 known-gap 如實量測）與
  `tests/api/test_ocr_e2e_tesseract.py`（端到端 Tesseract 量測，
  CI 缺工具 fail、產出 JSON 與 step summary）。
