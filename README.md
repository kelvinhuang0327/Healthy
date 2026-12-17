# Healthy

Healthy 是一個在本機執行的健康資料管理應用程式，目前版本為 `0.1.0`
（見 `package.json` 與 `pyproject.toml`）。它採用 modular monolith 架構：

- `apps/api/`：Python / FastAPI 後端，內部分為 domain、application、
  infrastructure 與 presentation 層。
- `apps/web/`：Next.js 前端（npm workspace `@healthy/web`）。
- `migrations/`：Alembic 資料庫 migration；資料庫結構變更應透過
  versioned migration 進行。
- `contracts/openapi/healthy-v1.yaml`：checked-in 的 OpenAPI contract，
  由 `make openapi-check` 與 runtime 產生的 OpenAPI 比對。
- `tests/api/`：pytest API 測試；`tests/browser/`：Playwright 瀏覽器測試。

帳號（Account）與健康資料主體（Person）的界線、session 與 ownership
原則，見 [docs/architecture/p0-identity-session-person.md](docs/architecture/p0-identity-session-person.md)。
文件總索引見 [docs/README.md](docs/README.md)。

> 本專案是軟體開發中的健康資料管理工具，不提供醫療診斷或治療建議；
> repo 內也沒有正式環境（production）部署文件，不要把本機執行方式
> 直接當成對外服務部署。

## 環境需求

版本以 repo 內的設定檔為準：

| 工具 | 要求 | 依據 |
| --- | --- | --- |
| Python | `>=3.14,<3.15` | `pyproject.toml` 的 `requires-python` |
| Node.js | `24.18.0`（`make node-check` 要求完全一致） | `.node-version`、`Makefile` |
| npm | `11.16.0` | `package.json` 的 `packageManager` |
| uv | 需要（`Makefile` 以 `uv sync` / `uv run` 管理 Python 依賴） | `Makefile` |

報告 OCR 相關功能另外依賴系統上的 Tesseract；CI 的安裝方式
（含繁體中文語言包）見 `.github/workflows/ci.yml`，本機環境需自行比照。

## 快速啟動（本機）

```bash
make install   # uv sync + npm ci + 安裝 Playwright Chromium
make local     # 準備本機資料庫並啟動 API 與 Web
```

`make local` 會先執行 `local-db-up`（建立本機資料目錄並套用
`alembic upgrade head`），再透過 `scripts/run_local.py` 同時啟動：

- Web：<http://127.0.0.1:3000>
- API：`http://127.0.0.1:8000`（僅供本機 Web 代理使用）

兩者都只綁定 `127.0.0.1`，即僅限本機存取。按 Ctrl-C 停止。

## 資料位置

預設值定義在 `Makefile`，可用同名變數覆寫（例如
`make local LOCAL_DATA_DIR=/path/to/data`）：

| 資料 | 預設位置 |
| --- | --- |
| 本機資料庫 | `~/.healthy/healthy.db`（`LOCAL_DATA_DIR` / `LOCAL_DATABASE_PATH`） |
| 本機備份 | `~/.healthy/backups/`（`LOCAL_BACKUP_DIR`） |
| 測試資料庫 | repo 根目錄 `.healthy-test.db`（`SQLITE_DATABASE_PATH`） |

健康資料與備份都不應提交到 git；`.gitignore` 已忽略 `*.db`、
`*.sqlite`、`*.sqlite3` 等本機資料檔案，但仍請在 commit 前檢查
`git status`。

## 備份與還原

先停止 Healthy，再執行：

```bash
make backup
make inspect-backup BACKUP=/path/to/healthy-backup.sqlite3.enc
make restore BACKUP=/path/to/healthy-backup.sqlite3.enc
```

- `make backup` 在備份目錄建立新的、不覆寫既有檔案的**雙層信封
  加密**備份（`.sqlite3.enc`，權限 `0600`），並寫入 checksum
  manifest。隨機資料金鑰分別被 macOS Keychain 與 Healthy
  passphrase（終端機 prompt、echo off、最短 12 字元）包裹，任一
  憑證可還原；passphrase 請存密碼管理器 + 紙本 recovery 信封，
  兩者與 Keychain 全失時備份不可救（無後門，見 ADR-0005）。
- `make inspect-backup` 以唯讀方式檢查備份檔的加密與權限狀態：
  雙層加密備份明確顯示已加密；plain SQLite 明確顯示未加密；其他
  非 plain SQLite 只會顯示無法確認，不會誤報為已加密。
  權限開放給其他使用者、或檔案無法辨識時，指令以非零狀態結束。
- `make restore` 會先驗證備份檔（manifest 存在時 checksum 不符
  直接拒絕還原），並要求在終端機輸入確認字串才會取代現有資料庫；
  取代前會先保存一份**雙層加密**的 pre-restore safety copy
  （`healthy-before-restore-*.sqlite3.enc`，權限 `0600`，預設保留
  最新 5 份）。還原預設以 Keychain 解密來源備份，異地副本可用
  `restore --passphrase` 以 passphrase 解密；缺憑證或憑證錯誤時
  fail-closed 拒絕、現有資料庫不變。舊版 v1 safety copy 仍可用
  `HEALTHY_BACKUP_KEY` 還原。明文舊備份可用
  `retire-plaintext-backups` 加密後移除，passphrase 輪替用
  `rewrap-backup`。詳見
  [備份與還原 Runbook](docs/backup-restore-runbook.md)。

## 測試與驗證

```bash
make test      # 完整驗證（見下）
make focused   # api-test + openapi-check + web-typecheck + browser-test
make help      # 列出常用指令
```

`make test` 依序執行：Node 版本檢查、migration cycle
（upgrade → downgrade base → upgrade → upgrade）、API lint（ruff）、
API typecheck（mypy）、API 測試（pytest）、OpenAPI parity、
Web typecheck、Web lint、Web production build、Playwright 瀏覽器測試。
CI（`.github/workflows/ci.yml`）以單一 `verify` job 執行相同組成的步驟。

推送前可先執行 `make api-format` 自動修正 ruff 格式（CI 的 API lint 會擋下格式差異）；
或安裝 pre-commit 後執行 `pre-commit install`，每次 commit 前自動跑同一組 ruff 檢查
（設定在 `.pre-commit-config.yaml`，使用 `uv.lock` 鎖定的 ruff 版本）。

個別指令：`make api-test`、`make api-lint`、`make api-typecheck`、
`make openapi-check`、`make web-typecheck`、`make web-lint`、
`make web-build`、`make browser-test`、`make migration-cycle`。

注意：`make migration-cycle` 與 `make browser-test` 會先刪除測試資料庫
檔案（`make db-reset`）。若你覆寫了 `SQLITE_DATABASE_PATH`，
執行前請確認它指向的是可刪除的測試檔案，不要指向正式資料。

Legacy PostgreSQL 檢查（`make legacy-postgres-test`）是 opt-in 的，
需要自行提供 synthetic 的 `LEGACY_POSTGRES_DATABASE_URL`，
不屬於預設 `make test`。

## 已知限制

- 僅提供本機執行方式；repo 內沒有 production 部署、TLS 或對外服務的設定與文件。
- 備份為雙層信封加密（Keychain + passphrase，ADR-0005）；本機資料庫本身未加密，安全性取決於存放位置與 FileVault。
- Node 版本被鎖定為 `24.18.0`，其他 24.x 版本會被 `make node-check` 擋下。
- OCR 需額外的系統套件（Tesseract 與語言包）與 `report-ocr` extra，
  `make install` 本身不安裝系統套件。
- 尚無 `LICENSE`、`CONTRIBUTING` 或 `CHANGELOG` 檔案。

## 文件索引

- [docs/README.md](docs/README.md)：文件總索引
- [docs/architecture/README.md](docs/architecture/README.md)：ADR 索引與編號制度
- [docs/architecture/p0-identity-session-person.md](docs/architecture/p0-identity-session-person.md)：P0 身分、session 與 Person ownership 原則（ADR-0001）
- [contracts/openapi/healthy-v1.yaml](contracts/openapi/healthy-v1.yaml)：OpenAPI contract
- [Makefile](Makefile)：本機執行、備份/還原與驗證指令的定義
- [.github/workflows/ci.yml](.github/workflows/ci.yml)：CI 驗證流程
