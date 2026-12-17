# Architecture Decision Records (ADR)

本目錄記錄 Healthy 的架構決策。ADR 的目的不是取代程式碼或測試，而是
讓「為什麼這樣做、代價是什麼、何時該重看」可追溯，避免後續變更在
不知情下推翻既有取捨。

## 索引

| 編號 | 決策 | 狀態 | 文件 |
|---|---|---|---|
| ADR-0001 | Modular monolith、Account/Person 界線、opaque server session、GET 唯讀、versioned migration | Accepted | [p0-identity-session-person.md](p0-identity-session-person.md)（既有檔名，保留以免連結失效） |
| ADR-0002 | OCR golden corpus 只用合成資料，parser 層 baseline 為變更閘門 | Accepted | [adr-0002-ocr-golden-corpus-baseline.md](adr-0002-ocr-golden-corpus-baseline.md) |
| ADR-0003 | 僅本機 loopback 執行；備份未加密為已知限制，須明確揭露 | Accepted（備份未加密限制已由 ADR-0005 取代） | [adr-0003-local-only-and-backup-disclosure.md](adr-0003-local-only-and-backup-disclosure.md) |
| ADR-0004 | Checked-in OpenAPI contract 與 runtime 產出比對（parity gate） | Accepted | [adr-0004-checked-in-openapi-contract.md](adr-0004-checked-in-openapi-contract.md) |
| ADR-0005 | 備份雙層信封加密（Keychain + passphrase） | Accepted（取代 ADR-0003 備份未加密限制） | [adr-0005-encrypted-backup-dual-key-custody.md](adr-0005-encrypted-backup-dual-key-custody.md) |

## 編號與狀態規則

- 新決策取下一個未用編號，檔名 `adr-NNNN-<kebab-case-slug>.md`；
  編號一經合併不重用、不改號。
- 狀態只用 `Proposed`、`Accepted`、`Superseded by ADR-NNNN`、
  `Deprecated`。取代舊決策時新增 ADR，並把舊 ADR 狀態改為
  `Superseded by ADR-NNNN`，不刪除舊文。
- 每份 ADR 至少包含：狀態、背景、決策、後果（含負面代價）、
  重看條件。證據（程式碼、測試、量測數字）以連結指向 repo 內
  檔案，不在 ADR 內複製會漂移的數字；必須引用數字時註明量測
  日期與來源檔案。
- ADR 記錄的是已做出的決策；尚未裁定的事項（例如備份金鑰保管、
  LICENSE、production/TLS 定位）不得寫成 Accepted，應維持
  Proposed 或只在相關 ADR 的「重看條件」中提及。
- 新增或取代 ADR 時，同步更新本索引與 `docs/README.md`。

## 模板

```markdown
# ADR-NNNN: <標題>

- 狀態：Proposed
- 日期：YYYY-MM-DD

## 背景

## 決策

## 後果

## 重看條件
```
