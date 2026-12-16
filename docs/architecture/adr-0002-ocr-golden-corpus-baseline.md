# ADR-0002: OCR golden corpus 只用合成資料，parser 層 baseline 為變更閘門

- 狀態：Accepted
- 日期：2026-12-16（回填既有決策；corpus 與 baseline 自 Phase 4 起實施）

## 背景

報告 OCR 候選解析的版式變化多（單位空格、括號、參考範圍分隔符等），
只靠個別案例測試無法判斷 parser 變更是否整體退步。同時，健康報告
屬敏感資料，不能把真實報告放進 repo 當測試樣本。

## 決策

- Golden corpus（`tests/fixtures/ocr_golden_corpus.json`）只放合成
  （synthetic）或經匿名化審核的樣本；每個 case 標註 `provenance`，
  量測 script 拒絕其他來源與疑似個資形狀的行。
- 量測為 parser 層級（模擬 OCR 文字行餵入 `parse_extracted_text`），
  不是端到端 Tesseract 辨識準確率；文件與報告不得把 parser F1
  宣稱為端到端準確率。
- Corpus 內的 `baseline` 是變更閘門：parser 或 corpus 變更後執行
  `scripts/measure_ocr_golden_corpus.py --check-baseline`，指標有
  任何變化（含改善）都必須在同一 PR 內刻意更新 baseline 並說明
  原因；`docs/ocr-golden-corpus.md` 的現況表須與 baseline 同步。
- 現況（2026-12-16 量測，parser v23）：50 case、173 預期候選、
  precision 1.0000 / recall 0.9884 / F1 0.9942（含 1 個刻意記錄的
  known-gap case，詳見 ocr-golden-corpus.md）。數字以 corpus `baseline`
  為準，本 ADR 不另行維護一份。

## 後果

- 正面：parser 退步在合併前可量測攔截；樣本政策使 repo 不含真實
  健康資料；baseline 更新留下刻意變更的紀錄。
- 負面：合成 corpus 覆蓋不到真實報告的全部版式與 OCR 雜訊，
  F1 1.0000 只代表合成樣本上無退步，不保證真實報告表現；
  端到端量測需另行建立並與 parser F1 分列。

## 重看條件

- 引入真實（匿名化）報告 corpus 的政策裁定後，更新樣本政策段落。
- 建立端到端 Tesseract 量測後，補記其指標定義與閘門方式，
  仍與 parser 層 baseline 分列。
