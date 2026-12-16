# Healthy 文件索引

本頁彙整 repo 內既有的文件與「以程式碼為準」的定義位置。
新增架構文件時，請一併在此登記，避免文件散落後無人維護。

## 入門

- [../README.md](../README.md)：專案定位、快速啟動、資料位置、
  備份/還原、測試指令與已知限制。

## 架構

- [architecture/p0-identity-session-person.md](architecture/p0-identity-session-person.md)：
  P0 原則——modular monolith 分層、Account 與 Person 的界線、
  opaque server session cookie、GET 唯讀、資料庫變更僅透過
  versioned migration。

架構決策採 ADR（Architecture Decision Record）編號制度，索引、編號
規則與模板見 [architecture/README.md](architecture/README.md)；上述 P0
文件登記為 ADR-0001（保留原檔名以免既有連結失效）。新增或取代決策
時，依該索引的規則新增編號 ADR 並同步更新索引。

## OCR 量測

- [ocr-golden-corpus.md](ocr-golden-corpus.md)：合成 OCR golden corpus
  的樣本政策、量測方式與現況 baseline（parser v23、45 case、
  150/150 候選、precision / recall / F1 皆 1.0000；parser 層量測）。

## API contract

- [../contracts/openapi/healthy-v1.yaml](../contracts/openapi/healthy-v1.yaml)：
  checked-in 的 OpenAPI contract。API 變更後需重新產生並通過
  `make openapi-check`（比對 checked-in contract 與 runtime OpenAPI），
  產生方式見 [../scripts/export_openapi.py](../scripts/export_openapi.py)。

## 指令與驗證的定義位置

文件中的指令若與下列檔案不一致，以下列檔案為準，並請修正文件：

- [../Makefile](../Makefile)：`make install`、`make local`、
  `make backup` / `make restore`、`make test` 等目標的實際定義，
  以及本機資料/備份目錄的預設值。
- [../.github/workflows/ci.yml](../.github/workflows/ci.yml)：
  CI `verify` job 的步驟與系統套件（Tesseract OCR 等）安裝方式。
- [../pyproject.toml](../pyproject.toml)：Python 版本範圍與後端依賴。
- [../package.json](../package.json) 與
  [../apps/web/package.json](../apps/web/package.json)：
  Node/npm 版本與前端 scripts。
- [../migrations/](../migrations/)：Alembic migration 歷史。
