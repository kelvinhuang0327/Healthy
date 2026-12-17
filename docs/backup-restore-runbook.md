# 備份與還原 Runbook（H6 雙層加密）

適用範圍：本機 SQLite 備份（`make backup`）、還原（`make restore`）
與還原前自動保存的 pre-restore safety copy。決策依據 ADR-0005
（金鑰保管選項 A：macOS Keychain + passphrase）。

## 現況與邊界（先讀）

- **一般備份與 safety copy 皆雙層信封加密**（v2，
  `healthy-backup-*.sqlite3.enc` /
  `healthy-before-restore-*.sqlite3.enc`，權限 `0600`，備份目錄
  `0700`，sidecar manifest checksum）。每份備份的隨機資料金鑰
  分別被 Keychain 包裹金鑰（service `healthy-backup`）與 Healthy
  passphrase 的 scrypt 衍生金鑰包裹，任一憑證可還原。
- **passphrase 保管**：與 FamilyPlatform 分開，存密碼管理器 +
  紙本 recovery 信封；永不進 git、log、argv、環境變數檔。CLI 以
  終端機 prompt（echo off）讀取，建立時重複確認、最短 12 字元。
  無後門：密碼管理器與紙本全失且原 Mac Keychain 不可用時，備份
  不可救。
- **非 macOS 建立備份 fail-closed**（無 Keychain 即無雙包裹，不
  默默降級為純 passphrase）；passphrase 還原在任何平台可用，是
  異地副本的復原路徑（`restore --passphrase`）。
- **Fail-closed**：缺憑證、錯 passphrase／錯金鑰、檔案竄改、
  manifest checksum 不符，皆在提示確認前拒絕還原，現有資料庫
  不變，也不產出部分明文。
- **舊格式相容**：H7 的 v1 safety copy 仍可用環境變數
  `HEALTHY_BACKUP_KEY`（base64 32-byte）還原；新備份不再產出 v1
  或明文。沒有 manifest 的舊備份仍可還原，但不受 checksum 保護。
- **明文淘汰**：`make retire-plaintext-backups` 逐份加密明文舊
  備份、驗證解密回原始 bytes 後才刪除明文；既有 `.enc` 孿生檔
  不符時停下、兩者皆不動。
- **輪替**：每年或懷疑外洩時 `make rewrap-backup BACKUP=<備份檔>`
  換 passphrase（只重新包裹資料金鑰）；實際外洩時須重加密或
  銷毀受影響的異地副本。
- **Retention**：safety copy 預設保留最新 5 份，
  `HEALTHY_SAFETY_COPY_RETENTION`（正整數）調整；設定無效時
  還原 fail-closed。

## Restore drill（演練，合成資料）

目的：證明「備份 → 還原 → 用 safety copy 復原」整條路徑可用，
且 checksum 不符時會拒絕。演練只用合成資料，不碰真實健康資料。
每季或 passphrase 輪替後，用 passphrase 在乾淨環境實際還原一份
異地副本；只驗證能解開不算完成。

1. 停掉本機 app（備份／還原需要資料庫鎖）。
2. `make backup`，依 prompt 輸入 passphrase（兩次）；確認備份
   目錄出現 `healthy-backup-*.sqlite3.enc` 與對應
   `.manifest.json`，權限皆為 `0600`。
3. `make inspect-backup BACKUP=<備份檔>`：顯示
   `Encryption: encrypted backup (dual-wrapped: ...)`，權限 private。
4. 修改一筆合成資料後 `make restore BACKUP=<備份檔>`，輸入
   passphrase 與確認字串；確認資料回到備份時點，且備份目錄
   出現 `healthy-before-restore-*.sqlite3.enc`＋manifest。
5. 復原演練：`make restore BACKUP=<safety copy>`，確認資料
   回到步驟 4 還原前的狀態。
6. 異地演練：在乾淨目錄以 `restore --passphrase` 還原一份
   備份副本，確認不依賴 Keychain 也能還原。
7. Checksum 拒絕演練：複製一份備份與 manifest 到暫存目錄，
   改動備份檔任一 byte 後嘗試還原，應被拒絕並顯示 checksum
   不符，現有資料庫不變。演練後刪除暫存複本。
8. Retention 檢查：safety copy 數量不超過
   `HEALTHY_SAFETY_COPY_RETENTION`（預設 5）。

自動化對應：`tests/api/test_local_data.py` 的 envelope 雙憑證／
錯憑證／竄改 table-driven 測試、retire、rewrap、passphrase-only
還原與 legacy v1 相容測試；CI 綠燈為驗收標準。真實 macOS
Keychain 路徑需在 Owner 的 Mac 首次實測。

## 故障處置

| 症狀 | 意義 | 處置 |
|---|---|---|
| `dual-wrapped safety copy, but the Healthy passphrase and/or Keychain key were not supplied` | 缺憑證，還原已拒絕、資料庫未變 | 依 prompt 輸入 passphrase；確認 Keychain 可用 |
| `failed authentication or has an unsupported format` | 憑證錯誤或備份損壞／被竄改 | 確認 passphrase；改用其他備份 |
| `checksum does not match its manifest` | 檔案與 manifest 不符，還原已拒絕 | 不要手改 manifest 繞過；改用其他備份並調查來源 |
| `require the macOS Keychain` | 非 macOS 建立備份 fail-closed | 在 Mac 上建立；還原可用 `--passphrase` |
| `permissions must be private (0700)` | 備份目錄權限過開 | 改用私人目錄 |
