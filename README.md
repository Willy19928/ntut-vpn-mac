# NTUT VPN for macOS

**中文** | [English](README.en.md)

在 macOS 上連線國立臺北科技大學 VPN（`vpn.ntut.edu.tw`，GlobalProtect）的腳本，使用 Homebrew 的 OpenConnect。Windows 版見 [ntut-vpn-windows](https://github.com/Willy19928/ntut-vpn-windows)。

> 本專案是個人工具，**不是**學校官方軟體，與國立臺北科技大學無關。

## 特色

- **中斷後自動重連**：學校官方用戶端連線約 4 小時就會被強制中斷。本腳本在連線中斷後會自動重新登入，不必回來重新輸入密碼。
- **授權只問一次**：執行期間每 60 秒續期 sudo 授權，數小時後重連也不會再跳出 Mac 登入密碼。
- **密碼不存檔**：VPN 密碼每次自己輸入，不寫進檔案或紀錄。
- **檢查 OpenConnect 簽章**：執行前用 `codesign` 驗證 `openconnect`，簽章無效就拒絕執行。
- **只清理自己的連線**：結束時只停止本腳本啟動的 OpenConnect，並清除 DNS 快取、撤銷 sudo 授權。

## 系統需求

- macOS（Apple Silicon 或 Intel）
- [Homebrew](https://brew.sh/) 與 OpenConnect
- 可使用 `sudo` 的帳號，也就是 Mac 的系統管理員帳號（建立 VPN 需要）

## 安裝

### 1. 安裝 Homebrew

已經裝過可以跳過。打開「終端機」，貼上 [Homebrew 官網](https://brew.sh/) 的安裝指令：

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

安裝過程會要求輸入 Mac 登入密碼。Apple Silicon 機型裝完後，照安裝程式最後的「Next steps」把 `brew` 加入 PATH，通常是：

```bash
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
eval "$(/opt/homebrew/bin/brew shellenv)"
```

### 2. 安裝 OpenConnect

```bash
brew install openconnect
```

確認安裝成功，且簽章有效（腳本執行前也會做同樣的檢查）：

```bash
openconnect --version
codesign -v "$(command -v openconnect)" && echo 簽章有效
```

腳本會在 `/opt/homebrew/bin`（Apple Silicon）與 `/usr/local/bin`（Intel）尋找 `openconnect`，不需要另外設定路徑。

### 3. 下載腳本並填入帳號

1. 下載 [`vpn.command`](vpn.command)，例如放在「下載項目」。
2. 用文字編輯器打開，在第 7 行填入你的 VPN 帳號：

   ```bash
   VPN_USER="你的帳號"
   ```

### 4. 開啟執行權限

從網頁下載的檔案沒有執行權限，雙擊會無法開啟。在終端機執行一次：

```bash
chmod +x ~/Downloads/vpn.command
```

第一次雙擊時，macOS 可能顯示「無法打開，因為無法驗證開發者」。這時在 Finder 對檔案按右鍵 →「打開」→ 再按「打開」；或到「系統設定」→「隱私權與安全性」，在下方找到 `vpn.command` 按「仍要打開」。之後就能直接雙擊。

不想處理執行權限時，也可以直接用 bash 執行，不需要 `chmod`：

```bash
bash ~/Downloads/vpn.command
```

## 使用方式

1. 雙擊 `vpn.command`（或在終端機執行），會開啟一個終端機視窗。
2. 先輸入 **Mac 登入密碼**（sudo 授權），再輸入 **VPN 密碼**。VPN 密碼須在 60 秒內輸入，輸入時不顯示。
3. 出現「VPN 隧道已建立」後即可使用校內資源。
4. 要斷線時在終端機按 **Ctrl+C**，腳本會停止 OpenConnect 並還原系統狀態。請不要直接關閉終端機視窗。

## 自動重連怎麼運作

- OpenConnect 在背景執行，腳本每 5 秒確認它是否還在。
- 連線中斷後等待 5 秒重新登入，連續失敗時逐次拉長（5 × 失敗次數 秒）。
- 連線維持 60 秒以上就把失敗次數歸零；連續失敗 3 次則停止，避免帳號被鎖定。
- 為了能重新登入，VPN 密碼在腳本執行期間保留在 shell 變數中，結束時覆寫並清除，不會寫入磁碟。

## 會修改什麼

- 連線時由 Homebrew 安裝的 vpnc-script 依學校伺服器下發的設定修改路由與 DNS，包括：
  - 在系統的 DNS 設定中加入 VPN 介面（`utun`）的 DNS。
  - 用 `networksetup -setdnsservers` 把目前使用中的網路服務（例如 Wi-Fi）的 DNS 改成學校的 DNS。這是**會保留到重新開機之後**的設定。
- 正常斷線時，vpnc-script 會移除 VPN 介面的 DNS，並把該網路服務的 DNS 設回「空白」（自動取得）。如果你原本有手動設定 DNS，斷線後需要自己重新設定。
- 結束時清除 DNS 快取（`dscacheutil -flushcache`、重新載入 `mDNSResponder`）並執行 `sudo -k`。
- 終端機的完整輸出會附加到 `~/vpn.log`（權限 600），超過 1 MB 時改名為 `~/vpn.log.old` 後重新開始。紀錄裡不含密碼，但含帳號與連線資訊。
- 執行期間在家目錄放一個暫存的 PID 檔 `~/.vpn_ntut_<PID>.pid`，結束時刪除。

## 故障排除

### 顯示「找不到 openconnect 執行檔」

OpenConnect 沒有安裝，或不在 `/opt/homebrew/bin`、`/usr/local/bin`。照「安裝」的第 1、2 步安裝，並用 `command -v openconnect` 確認路徑。

### 顯示「缺乏有效的 macOS 程式碼簽章」

`openconnect` 的簽章檢查沒有通過，腳本會拒絕執行。重新安裝後再試：

```bash
brew reinstall openconnect
codesign -v "$(command -v openconnect)" && echo 簽章有效
```

### 雙擊無法開啟

見「安裝」第 4 步：先 `chmod +x`，第一次用右鍵「打開」，或改用 `bash vpn.command` 執行。

### 連續失敗 3 次後停止

腳本最多連續嘗試 3 次，避免帳號被鎖定。帳號（第 7 行）或密碼錯誤時也會用掉這 3 次，請先確認帳密，再確認一般網路正常，然後重新執行。

### 非正常結束後無法上網

強制結束終端機、腳本被強制停止、當機或斷電時，可能沒有執行斷線清理。依序檢查：

**1. 確認沒有殘留的 OpenConnect**

OpenConnect 是在背景執行的，腳本被強制停止時它可能還在跑：

```bash
pgrep -l openconnect
```

有結果的話，先讓它正常結束，它會自己執行斷線清理：

```bash
sudo kill -INT $(pgrep openconnect)
```

**2. 確認 DNS 已經清掉**

這一步最重要。學校的 DNS 是寫進網路服務設定的，重新開機也不會消失；沒有連 VPN 時通常連不到學校的 DNS，就會出現「有網路但開不了網頁」。

先列出網路服務名稱，再查看目前使用中那一個（通常是 `Wi-Fi`）的 DNS：

```bash
networksetup -listallnetworkservices
networksetup -getdnsservers Wi-Fi
```

- 顯示 `There aren't any DNS Servers set on Wi-Fi.`：正常，DNS 由網路自動提供。
- 顯示學校的 DNS 位址（連線時 OpenConnect 畫面上出現的位址）：DNS 沒有清掉，執行下面的指令改回自動取得：

  ```bash
  sudo networksetup -setdnsservers Wi-Fi Empty
  ```

  原本有手動設定 DNS 的話，改成設回你自己的 DNS，例如 `sudo networksetup -setdnsservers Wi-Fi 1.1.1.1 8.8.8.8`。

也可以在「系統設定」→「網路」→「Wi-Fi」→「詳細資訊」→「DNS」查看與刪除。

再確認系統的 DNS 解析設定裡沒有殘留 VPN 介面：

```bash
scutil --dns | grep -n utun
```

沒有連 VPN 時應該沒有結果。有的話，重新執行一次 `vpn.command`，連上後按 Ctrl+C 正常斷線，讓 vpnc-script 移除它；或重新開機。

最後清除 DNS 快取：

```bash
sudo dscacheutil -flushcache
sudo killall -HUP mDNSResponder
```

**3. 確認路由**

```bash
netstat -rn -f inet | grep utun
```

沒有連 VPN、也沒有使用其他 VPN 軟體時，應該沒有指向 `utun` 的 IPv4 路由。殘留的路由在關閉再開啟 Wi-Fi 或重新開機後會清除。

**4. 還是不行**

關閉再開啟 Wi-Fi，或重新開機。重新開機會清除路由與 VPN 介面，但**不會**清除第 2 步寫進網路服務的 DNS，所以第 2 步仍要確認。

## 授權

[GNU General Public License v3.0](LICENSE)
