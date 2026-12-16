# 備份與還原 Runbook（H7＋H8）

適用範圍：本機 SQLite 備份（`make backup`）、還原（`make restore`）
與還原前自動保存的 pre-restore safety copy。

## 現況與邊界（先讀）

- **Safety copy 已加密**（H7）：還原覆蓋既有資料庫前，系統先把目前
  資料庫加密保存為 `healthy-before-restore-*.sqlite3.enc`（權限
  `0600`，備份目錄 `0700`），並寫入 sidecar manifest
  （`<檔案>.manifest.json`，同為 `0600`）。
- **一般備份仍未加密**：`make backup` 產出的仍是 plain SQLite。
  加密備份格式（H6）與金鑰保管方式（H5：keychain／passphrase／KMS）
  尚未裁定，本 runbook 不預設裁定結果；在 H5/H6 落地前，一般備份
  必須存放在私人位置，程式輸出也會揭露未加密狀態。
- **金鑰注入點**：safety copy 使用環境變數 `HEALTHY_BACKUP_KEY`
  （base64 編碼的 32-byte 金鑰）。Healthy 不儲存金鑰；金鑰遺失
  等同 safety copy 無法還原。金鑰保管方式待 H5 裁定，屆時可由
  keychain 等機制餵入同一注入點。
- **Fail-closed**：覆蓋既有資料庫的還原若未設定
  `HEALTHY_BACKUP_KEY`，會在提示確認前直接拒絕，資料庫不變。
  還原加密 safety copy 同樣需要正確金鑰；金鑰錯誤或檔案被竄改
  會在驗證階段拒絕，不會觸碰現有資料庫。
- **Checksum 拒絕還原**（H8）：備份與 safety copy 皆有 manifest
  （SHA-256＋檔案大小）。還原時若 manifest 存在但 checksum／大小
  不符、格式不支援或無法解析，還原會被拒絕且現有資料庫不變。
  沒有 manifest 的舊備份仍可還原（向後相容），但不受 checksum
  保護，建議重新備份取得 manifest。
- **Retention**：safety copy 預設保留最新 5 份，超過的舊份（含
  manifest）在新 safety copy 建立後自動刪除。以
  `HEALTHY_SAFETY_COPY_RETENTION`（正整數）調整；設定無效時還原
  fail-closed。

## 產生金鑰（一次性）

```bash
uv run --directory apps/api python -m healthy.local_data generate-backup-key
```

把輸出存入私人位置（密碼管理器等），並在執行還原的 shell 設定：

```bash
export HEALTHY_BACKUP_KEY='<上一步輸出>'
```

不要把金鑰寫入 repo、備份目錄或與 safety copy 相同的位置。

## Restore drill（演練，合成資料）

目的：證明「備份 → 還原 → 用 safety copy 復原」整條路徑可用，
且 checksum 不符時會拒絕。演練只用合成資料，不碰真實健康資料。

1. 停掉本機 app（備份／還原需要資料庫鎖）。
2. 設定 `HEALTHY_BACKUP_KEY`（見上）。
3. `make backup`，確認備份目錄出現 `healthy-backup-*.sqlite3`
   與對應 `.manifest.json`，權限皆為 `0600`。
4. `make inspect-backup BACKUP=<備份檔>`：一般備份顯示
   `Encryption: unencrypted (plain SQLite).`（已知限制，見邊界）。
5. 修改一筆合成資料後 `make restore BACKUP=<備份檔>`，輸入確認
   字串；確認資料回到備份時點，且備份目錄出現
   `healthy-before-restore-*.sqlite3.enc`＋manifest。
6. `make inspect-backup BACKUP=<safety copy>`：顯示
   `Encryption: Healthy encrypted safety copy.`，權限 private。
7. 復原演練：`make restore BACKUP=<safety copy>`，確認資料回到
   步驟 5 還原前的狀態（safety copy 可解密還原）。
8. Checksum 拒絕演練：複製一份備份與 manifest 到暫存目錄，改動
   備份檔任一 byte 後嘗試還原，應被拒絕並顯示 checksum 不符，
   現有資料庫不變。演練後刪除暫存複本。
9. Retention 檢查：safety copy 數量不超過
   `HEALTHY_SAFETY_COPY_RETENTION`（預設 5）。

自動化對應：`tests/api/test_local_data.py` 的
`test_restore_from_encrypted_safety_copy_drill`、
`test_restore_refuses_manifest_checksum_mismatch`、
`test_safety_copy_retention_prunes_oldest` 等 table-driven 測試
覆蓋上述路徑；CI 綠燈為驗收標準。

## 故障處置

| 症狀 | 意義 | 處置 |
|---|---|---|
| `HEALTHY_BACKUP_KEY is not set` | 未設定金鑰，還原已拒絕、資料庫未變 | 設定金鑰後重試 |
| `failed authentication` | 金鑰錯誤或 safety copy 損壞／被竄改 | 確認金鑰；改用其他備份 |
| `checksum does not match its manifest` | 檔案與 manifest 不符，還原已拒絕 | 不要手改 manifest 繞過；改用其他備份並調查來源 |
| `permissions must be private (0700)` | 備份目錄權限過開 | 改用私人目錄 |
