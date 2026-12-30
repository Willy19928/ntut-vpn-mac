# NTUT VPN for macOS

**中文** | [English](README.en.md)

在 macOS 上連線國立臺北科技大學 VPN（`vpn.ntut.edu.tw`，GlobalProtect）的腳本，使用 Homebrew 的 OpenConnect。Windows 版見 [ntut-vpn-windows](https://github.com/Willy19928/ntut-vpn-windows)。

> 本專案是個人工具，**不是**學校官方軟體，與國立臺北科技大學無關。

## 特色

- **中斷後自動重連**：學校官方用戶端連線約 4 小時就會被強制中斷。本腳本在連線中斷後會自動重新登入，不必回來重新輸入密碼。
- **授權只問一次**：開始時輸入一次 Mac 登入密碼，之後重連或電腦睡眠醒來都不會再問。
- **密碼不存檔**：VPN 密碼每次自己輸入，不寫進檔案或紀錄。
- **檢查 OpenConnect 簽章**：執行前用 `codesign` 驗證 `openconnect`，簽章無效就拒絕執行。Homebrew 的 Intel 版沒有簽章，會略過這項檢查。
- **還原網路設定**：結束時停止自己啟動的 OpenConnect，並把 DNS 改回連線前的設定。

## 系統需求

- macOS（Apple Silicon 或 Intel；Homebrew 已停止支援 Intel，安裝時要從原始碼編譯，需要很久）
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

確認安裝成功，且簽章有效（腳本執行前也會做同樣的檢查；Intel 版會顯示沒有簽章，屬於正常）：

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
4. 要斷線時在終端機按 **Ctrl+C**，等出現「VPN 服務已完全終止」。直接關閉視窗也會斷線並還原網路設定。

## 自動重連怎麼運作

- 通道短暫中斷時，OpenConnect 會先自己重連；120 秒內沒有恢復就重新登入。
- 穩定連線（60 秒以上）結束後立即重新登入。之後若又失敗，依序等 5、10、20、30 秒再試，連續失敗 5 次就停止。
- 學校伺服器連不上或沒有正常回應時（例如斷網、伺服器維護）最多重試 60 分鐘，不算在 5 次內；這時還沒有送出密碼。
- 第一次連線就失敗，或帳密被拒、憑證驗證失敗時立即停止，不會反覆送出密碼。
- 只走 HTTPS/TLS 通道（`--no-dtls`），避免 ESP/UDP 通道在學校定期更換金鑰時中斷數分鐘。
- 為了能重新登入，VPN 密碼在執行期間保留在記憶體中，不會寫入磁碟。

## 會修改什麼

- 連線時由 Homebrew 安裝的 vpnc-script 依學校伺服器下發的設定修改路由與 DNS，包括：
  - 在系統的 DNS 設定中加入 VPN 介面（`utun`）的 DNS。
  - 用 `networksetup -setdnsservers` 把目前使用中的網路服務（例如 Wi-Fi）的 DNS 改成學校的 DNS。這是**會保留到重新開機之後**的設定。
- 斷線時移除上述設定，並把 DNS 改回連線前的樣子（包括你手動設定的 DNS）。
- 執行期間的狀態放在 `/var/db/ntut-vpn`（只有 root 能讀，不含密碼），結束時刪除。
- 終端機的完整輸出會附加到 `~/vpn.log`（權限 600），超過 1 MB 時改名為 `~/vpn.old.log` 後重新開始。紀錄不含密碼、登入 cookie 與帳號，但含連線資訊。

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

### 顯示「第一次連線失敗」或「登入被拒」

先確認帳號（第 7 行）和密碼，再確認一般網路正常，然後重新執行。

### 當機或斷電後無法上網

學校的 DNS 是寫進網路服務設定的，重新開機也不會消失，可能變成「有網路但開不了網頁」。重新執行一次 `vpn.command`，它會先還原上次留下的設定。

也可以手動改回自動取得（`Wi-Fi` 換成你使用的網路服務）：

```bash
sudo networksetup -setdnsservers Wi-Fi Empty
```

原本有手動設定 DNS 的話，把 `Empty` 換成你自己的 DNS。

## 授權

[GNU General Public License v3.0](LICENSE)
