# 安全性

## 回報問題

發現安全問題時，請用 GitHub 的 [Private vulnerability reporting](https://github.com/Willy19928/ntut-vpn-mac/security/advisories/new) 私下回報，不要開公開 issue。回報時請不要附上 VPN 帳號、密碼或 `~/vpn.log` 的完整內容。

## 設計範圍

- VPN 密碼以 `read -s` 輸入，經由管線交給 OpenConnect，不寫入命令列、檔案或紀錄；執行期間保留在記憶體中以便重連。這可以減少暴露，但不保證密碼不會出現在程序記憶體中。
- 帳號寫在腳本裡，也會出現在 OpenConnect 的命令列；`~/vpn.log` 會遮蔽帳號與登入 cookie。
- 伺服器 TLS 憑證驗證維持開啟，沒有略過驗證的選項。
- 執行前以 `codesign -v` 檢查 `openconnect` 的簽章；這只確認簽章有效，不確認簽署者身分。
- 負責連線與重連的部分在執行期間以 root 身分執行，只需授權一次；結束時以 `sudo -k` 撤銷授權。
