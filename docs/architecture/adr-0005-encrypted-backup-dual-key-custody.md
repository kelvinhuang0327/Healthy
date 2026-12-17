# ADR-0005: 備份雙層信封加密（Keychain + passphrase）

- 狀態：Accepted（取代 ADR-0003 的「備份未加密」已知限制部分）
- 日期：2026-12-17

## 背景

一般備份原為未加密 SQLite（ADR-0003 已知限制），pre-restore safety
copy 以環境變數 `HEALTHY_BACKUP_KEY` 加密（H7），金鑰保管方式（H5）
未裁定。備份檔一旦離開本機（雲端同步、USB、誤傳、誤 commit）即
可被任何人讀取。Owner 於 2026-12-17 裁定選項 A：雙層信封加密，
與 FamilyPlatform 同策略、不同 passphrase。

## 決策

實作於 `apps/api/healthy/local_data.py`（H6）：

1. **信封格式 v2**（`HEALTHY-ENC2`、`.sqlite3.enc`）：每份備份隨機
   32-byte DEK 加密 payload（stdlib HMAC-SHA256 counter-mode keystream
   + encrypt-then-MAC，與 v1 相同原語）；DEK 分別被 macOS Keychain
   隨機包裹金鑰（service `healthy-backup`、account
   `healthy-backup-v1`）與 passphrase 的 scrypt 衍生金鑰
   （N=32768、r=8、p=1、每份 salt，參數存於包裹並在解密時做上下限
   檢查）包裹，任一憑證可解。Header 欄位綁入所有 tag，竄改
   kind/created_at 或交換包裹皆驗證失敗。
2. **保管**：Healthy passphrase 與 FamilyPlatform 分開，存密碼管理
   器 + 紙本 recovery 信封；永不進 git、log、argv、環境變數檔。
   CLI 以終端機 prompt（echo off）讀取，建立時需重複確認、最短
   12 字元。非 macOS 建立備份 fail-closed（無 Keychain 即無雙包裹，
   不默默降級）；passphrase 還原在任何平台可用，為異地復原路徑。
3. **Fail-closed**：錯 passphrase／錯金鑰、竄改、未知格式、敵意
   KDF 參數一律以單一泛用錯誤拒絕還原，不產出部分明文。
   `inspect-backup` 明確顯示已加密（dual-wrapped）／未加密／無法
   確認，不誤報。
4. **寫入路徑**：`make backup` 與 safety copy 皆產出 v2 信封，
   發布前先證明信封可解密回完全相同 bytes；權限 0600、目錄 0700、
   manifest checksum 不變。舊 v1 safety copy 仍可用
   `HEALTHY_BACKUP_KEY` 還原（向後相容，不再產出 v1）。
5. **明文淘汰**：`retire-plaintext-backups` 逐份加密明文備份、
   驗證解密回原始 bytes 後才刪除明文；既有 `.enc` 孿生檔不符時
   停下、兩者皆不動。
6. **輪替**：每年或懷疑外洩時以 `rewrap-backup` 換 passphrase
   （只重新包裹 DEK，payload 與 Keychain 包裹不動）；實際外洩時
   須重加密或銷毀受影響的異地副本。
7. **還原演練**：每季或輪替後以 passphrase 在乾淨環境實際還原
   一份異地副本；只驗證能解開不算完成。自動化覆蓋見
   `tests/api/test_local_data.py`。

## 後果

- 無後門：密碼管理器與紙本信封全失且原 Mac Keychain 不可用時，
  備份不可救；以雙保管壓低風險，不以弱化加密換取。
- 加密擋備份檔外流，不擋以 Owner 身分執行中的惡意程式，也不
  解決只有本機一份的可用性問題；異地副本現在可安全放雲端。
- `security add-generic-password -w` 會短暫在 argv 暴露包裹金鑰
  給同使用者程序；在此威脅模型下接受。
- 真實 macOS Keychain 路徑需在 Owner 的 Mac 首次實測（本機 CI 為
  Linux，Keychain 以注入假金鑰測試）。
- 仍開放：launchd 定時備份（H9，加密落地後再啟用）、異地副本
  位置、本機資料庫靜態加密。

## 重看條件

Keychain 取得方式改變、passphrase 保管工具更換、或需要排程備份
免 prompt 時重看；排程需求不得以把 passphrase 寫入環境變數檔解決。
