# AGENTS.md

給 Codex／Claude Code 等 coding agent 的規則。提示詞寫「須使用 /fable-method」時，指的就是下面這一節。

## /fable-method

1. 一個 PR 修掉整類問題，不只修單一案例。
2. 用表格驅動測試涵蓋整類案例。
3. CI 綠燈是唯一的驗收標準。
4. 不開只有文件、只有釘選雜湊或只有逐項 verifier 的 PR。

最小文件治理、最大實作，不新增沒有意義的檢核。

## 指令（與 `.github/workflows/ci.yml` 相同；Node 必須剛好 24.18.0，Python 3.14 + uv）

- 安裝：`make install`（`uv sync --all-groups --frozen`、`npm ci`、Playwright Chromium）；CI 另跑 `uv sync --all-groups --extra report-ocr --extra legacy-postgres --frozen`
- 全部驗證：`make test`；CI 依序跑 `make migration-cycle`、`make api-lint`、`make api-typecheck`、`make api-test`、`make openapi-check`、`make web-typecheck`、`make web-lint`、`make web-build`、`make browser-test`
- `make browser-test` 需要 `HEALTHY_TEST_FIXTURE_DIR=<可刪的暫存目錄>` 與 `HEALTHY_TEST_RETRY_MODEL_SOURCE=<tessdata 目錄>`；OCR 需系統套件 `tesseract-ocr`、`tesseract-ocr-chi-tra`（`make install` 不裝）
- 格式自動修正：`make api-format`（CI 的 `api-lint` 會擋 ruff 格式差異）

## 必知事項

- CI 最後檢查 `git status --porcelain` 必須為空：測試不可修改或新增任何追蹤中的檔案。
- 測試資料庫是 SQLite `.healthy-test.db`（`SQLITE_DATABASE_PATH`），由 alembic migration 建立；`make migration-cycle`／`make browser-test` 會先 `make db-reset` 刪掉它。
- 改 DB schema 要在 `migrations/versions/` 加 migration；`make migration-cycle` 會跑 upgrade → downgrade base → upgrade。
- 改 API 要重新產生 `contracts/openapi/healthy-v1.yaml`（`scripts/export_openapi.py`），否則 `make openapi-check` 失敗。
- Legacy PostgreSQL 測試是 opt-in：CI 用 postgres:16 service 並設 `HEALTHY_RUN_LEGACY_POSTGRES_TESTS=true`；本機用 `make legacy-postgres-test LEGACY_POSTGRES_DATABASE_URL=<synthetic URL>`。
