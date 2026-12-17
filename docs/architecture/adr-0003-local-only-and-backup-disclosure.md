# ADR-0003: 僅本機 loopback 執行；備份未加密為已知限制，須明確揭露

- 狀態：Accepted（備份未加密已知限制已由 ADR-0005 取代：一般備份
  與 safety copy 皆為雙層信封加密）
- 日期：2026-12-16（回填既有決策與限制）

## 背景

Healthy 是在本機執行的健康資料管理工具，repo 內沒有 production
部署、TLS 或對外服務文件。本機備份與 pre-restore safety copy
目前皆為未加密 SQLite 檔案。

## 決策

- Web 與 API 只綁定 `127.0.0.1`，僅限本機存取；本機執行方式
  不得直接當成對外服務部署。
- 備份未加密是已知限制而非設計目標：在加密備份落地前，README、
  備份/還原指令輸出與 inspect 結果必須明確揭露未加密狀態，
  不得誤報為已加密；備份應存放在私人位置。
- 健康資料與備份不提交 git（`.gitignore` 忽略資料庫檔案，
  commit 前仍須檢查）。

## 後果

- 正面：攻擊面限於本機；使用者在備份當下即被告知未加密風險，
  不會誤以為已有保護。
- 負面：備份檔案一旦外流即等同健康資料外流；loopback-only
  使多裝置/遠端使用不在目前範圍。

## 重看條件

- 2026-12-16（H7+H8）：safety copy 已加密（金鑰經
  `HEALTHY_BACKUP_KEY` 環境注入、權限 `0600`、retention 預設 5 份），
  備份與 safety copy 皆有 checksum manifest、不符拒絕還原。金鑰
  保管方式（H5）與一般備份加密格式（H6）仍未裁定，本 ADR 的
  「一般備份未加密須揭露」限制維持；H5/H6 裁定並落地後以新 ADR
  取代本 ADR 的備份段落。
- Production/TLS 定位裁定後，以新 ADR 記錄對外服務的威脅模型
  與部署方式；未裁定前維持 loopback-only。
