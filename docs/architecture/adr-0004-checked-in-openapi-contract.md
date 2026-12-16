# ADR-0004: Checked-in OpenAPI contract 與 runtime 產出比對（parity gate）

- 狀態：Accepted
- 日期：2026-12-16（回填既有決策）

## 背景

API contract 若只存在於 runtime 產出，變更不易在 code review 中
被看見，也無法讓前端與測試對照固定版本。

## 決策

- `contracts/openapi/healthy-v1.yaml` 為 checked-in contract；
  API 變更後重新產生（`scripts/export_openapi.py`），並以
  `make openapi-check` 比對 checked-in contract 與 runtime
  OpenAPI，不一致即驗證失敗。
- CI `verify` job 與本機 `make test` 執行相同組成的步驟，
  parity gate 在兩處一致。

## 後果

- 正面：API 變更在 PR diff 中可見；contract 漂移在合併前攔截。
- 負面：每次 API 變更需多一步重新產生 contract；產生結果的
  雜訊 diff 需在 review 時分辨實質變更。

## 重看條件

- API 版本策略（v2、棄用期）或 contract 產生工具變更時，
  更新或取代本 ADR。
