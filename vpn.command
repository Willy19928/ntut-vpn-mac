#!/bin/bash

set -euo pipefail

# 1. 核心參數
VPN_HOST="vpn.ntut.edu.tw"
VPN_USER=""  # 填入你的 VPN 帳號
LOGFILE="$HOME/vpn.log"
PASSWORD=""
PID_FILE="$HOME/.vpn_ntut_$$.pid"
SUDO_PROMPT="請輸入 Mac 登入密碼以授權 VPN: "
SUDO_KEEPALIVE_PID=""

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

# 2. 系統授權：明確標示為 Mac 登入密碼，並在腳本執行期間續期授權
sudo_mac() {
    sudo -p "$SUDO_PROMPT" "$@"
}

sudo_mac -v
echo

# 3. 安全性強化：鎖死 Log 權限與輪替
touch "$LOGFILE"
chmod 600 "$LOGFILE"

LOG_SIZE=$(stat -f%z "$LOGFILE" 2>/dev/null || echo 0)
if [[ "$LOG_SIZE" -gt 1048576 ]]; then
    mv "$LOGFILE" "${LOGFILE}.old"
    chmod 600 "${LOGFILE}.old"
    touch "$LOGFILE"
    chmod 600 "$LOGFILE"
fi

exec > >(tee -a "$LOGFILE") 2>&1

echo "=== 北科大 VPN 工具 ==="
date

# 4. Binary 完整性與來源驗證
if ! command -v openconnect >/dev/null; then
    echo "[錯誤] 找不到 openconnect 執行檔"
    exit 1
fi
OPENCONNECT_BIN="$(command -v openconnect)"

if [[ ! -x "$OPENCONNECT_BIN" ]]; then
    echo "[錯誤] 執行檔缺乏執行權限，拒絕執行"
    exit 1
fi

if ! codesign -v "$OPENCONNECT_BIN" &>/dev/null; then
    echo "[錯誤] $OPENCONNECT_BIN 缺乏有效的 macOS 程式碼簽章！"
    echo "       系統已強制攔截。請確認 Homebrew 來源是否遭到惡意替換。"
    exit 1
fi
echo "[資訊] 載入執行檔: $OPENCONNECT_BIN (簽章狀態：安全)"

# 5. 清理：只終止本腳本啟動的 OpenConnect
cleanup() {
    if [[ "${_CLEANUP_DONE:-0}" == 1 ]]; then return; fi
    _CLEANUP_DONE=1

    echo -e "\n[系統維護] 啟動精準下線程序..."

    if [[ -s "$PID_FILE" ]]; then
        local TARGET_PID
        TARGET_PID=$(cat "$PID_FILE")

        if declare -F openconnect_is_running >/dev/null && \
           openconnect_is_running "$TARGET_PID" && \
           sudo_mac kill -0 "$TARGET_PID" 2>/dev/null; then
            echo "  - 鎖定專屬 PID: $TARGET_PID，發送 SIGINT..."
            sudo_mac kill -SIGINT "$TARGET_PID" 2>/dev/null || true

            local WAIT_TIME=0
            while sudo_mac kill -0 "$TARGET_PID" 2>/dev/null; do
                if [[ "$WAIT_TIME" -ge 5 ]]; then
                    echo "  - [警告] 進程無回應，執行強制抹殺 (SIGKILL)"
                    sudo_mac kill -SIGKILL "$TARGET_PID" 2>/dev/null || true
                    break
                fi
                sleep 1
                WAIT_TIME=$((WAIT_TIME + 1))
            done
            echo "  - 目標進程 ($TARGET_PID) 已徹底清除"
        fi
    fi
    rm -f "$PID_FILE"

    echo "  - 清除 macOS DNS 快取與路由污染..."
    sudo_mac dscacheutil -flushcache || true
    sudo_mac killall -HUP mDNSResponder || true

    if [[ -n "${PASSWORD:-}" ]]; then
        PASSWORD=$(printf '%*s' "${#PASSWORD}" '')
        unset PASSWORD
    fi

    if [[ -n "${SUDO_KEEPALIVE_PID:-}" ]]; then
        kill "$SUDO_KEEPALIVE_PID" 2>/dev/null || true
        wait "$SUDO_KEEPALIVE_PID" 2>/dev/null || true
    fi

    echo "  - 撤銷系統授權 Token..."
    sudo -k

    echo "[完成] 系統狀態已安全還原"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

# sudo 的預設授權通常只維持數分鐘；定期續期可避免數小時後重連時再次詢問。
# 使用 -n，確保背景程序本身永遠不會跳出密碼提示。
(
    while sudo -n -v 2>/dev/null; do
        sleep 60
    done
) &
SUDO_KEEPALIVE_PID=$!

# 6. 寫入 PID File 並強制上鎖
rm -f "$PID_FILE"
touch "$PID_FILE"
chmod 600 "$PID_FILE"

# 7. 資安輸入 (這裡原本就有 echo，所以排版沒問題)
read -s -t 60 -p "請輸入 VPN 密碼（限時 60 秒）: " PASSWORD || true
echo

if [[ -z "${PASSWORD:-}" ]]; then
    echo "[錯誤] 操作逾時或未輸入密碼"
    exit 1
fi

echo "[連線] 啟動 Supervisor 守護與加密隧道..."

# 8. Supervisor：只計算「連線未成功或未穩定」的連續失敗
MAX_RETRIES=3
RETRY_COUNT=0
STABLE_CONNECTION_SECONDS=60

openconnect_is_running() {
    local CHECK_PID="$1"
    local COMMAND_NAME=""

    [[ "$CHECK_PID" =~ ^[0-9]+$ ]] || return 1
    COMMAND_NAME=$(ps -p "$CHECK_PID" -o comm= 2>/dev/null || true)
    [[ "${COMMAND_NAME##*/}" == "openconnect" ]]
}

while [[ $RETRY_COUNT -lt $MAX_RETRIES ]]; do
    echo "[資訊] 建立連線至 $VPN_HOST (嘗試次數: $((RETRY_COUNT + 1))/$MAX_RETRIES) ..."

    : > "$PID_FILE"

    if printf '%s\n' "$PASSWORD" | sudo_mac "$OPENCONNECT_BIN" \
        --protocol=gp \
        --usergroup gateway \
        --background \
        --pid-file="$PID_FILE" \
        --user="$VPN_USER" \
        --passwd-on-stdin \
        --non-inter \
        "$VPN_HOST"; then

        VPN_PID=$(cat "$PID_FILE" 2>/dev/null || true)

        if openconnect_is_running "$VPN_PID"; then
            CONNECTED_AT=$(date +%s)
            CONNECTION_STABLE=0
            echo "[資訊] VPN 隧道已建立；穩定 $STABLE_CONNECTION_SECONDS 秒後重設連續失敗計數。"

            while openconnect_is_running "$VPN_PID"; do
                if [[ "$CONNECTION_STABLE" -eq 0 ]] && \
                   [[ $(( $(date +%s) - CONNECTED_AT )) -ge $STABLE_CONNECTION_SECONDS ]]; then
                    RETRY_COUNT=0
                    CONNECTION_STABLE=1
                    echo "[資訊] VPN 連線已穩定，連續失敗計數已重設為 0。"
                fi
                sleep 5
            done

            echo "[警告] VPN 隧道已中斷。"

            if [[ "$CONNECTION_STABLE" -eq 0 ]]; then
                RETRY_COUNT=$((RETRY_COUNT + 1))
            fi
        else
            echo "[警告] OpenConnect 回報已連線，但找不到有效的背景程序。"
            RETRY_COUNT=$((RETRY_COUNT + 1))
        fi
    else
        RETRY_COUNT=$((RETRY_COUNT + 1))
    fi

    if [[ $RETRY_COUNT -ge $MAX_RETRIES ]]; then
        echo "[錯誤] 連續連線失敗達上限 ($MAX_RETRIES 次)，Supervisor 停止重試，避免帳號遭鎖定。"
        break
    fi

    WAIT_SEC=$(( 5 * (RETRY_COUNT > 0 ? RETRY_COUNT : 1) ))
    echo "[警告] Supervisor 將於 $WAIT_SEC 秒後嘗試重建連線；下次成功穩定後會重新由 1/$MAX_RETRIES 計算。"
    sleep "$WAIT_SEC"
done

# 9. 記憶體卸載
PASSWORD=$(printf '%*s' "${#PASSWORD}" '')
unset PASSWORD

echo "[結束] VPN 服務已完全終止"