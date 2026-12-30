#!/bin/bash

set -uo pipefail

# 1. 核心參數
VPN_HOST="vpn.ntut.edu.tw"
VPN_USER=""  # 填入你的 VPN 帳號

LOGFILE="$HOME/vpn.log"
OLD_LOGFILE="$HOME/vpn.old.log"  # 超過 1 MB 時換下來的上一份
SUDO_PROMPT="請輸入 Mac 登入密碼以授權 VPN: "
STATE_DIR="/private/var/db/ntut-vpn"  # 只有 root 能讀；正常結束時會刪除

MAX_FAILURES=5            # 連上過之後，連續失敗幾次就停止
CONNECT_SECONDS=180       # 從登入到設定完路由最多等多久
STABLE_SECONDS=60         # 連線維持多久才算穩定
WARN_SECONDS=3            # 通道中斷多久才顯示警告
RECOVER_SECONDS=120       # OpenConnect 自己重連最多等多久
UNREACHABLE_SECONDS=3600  # 伺服器連不上或沒有正常回應時最多重試多久（不含睡眠時間）
STOP_SECONDS=20           # 斷線時等 OpenConnect 自己結束多久

say() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }

# ---------------------------------------------------------------------------
# 2. 監控程式：以 root 執行，整段期間只需要一次 sudo 授權，睡眠多久都不會過期
# ---------------------------------------------------------------------------

# 清醒時間：電腦睡眠或時鐘跳動時只算 1 秒，不會一喚醒就誤判逾時。
AWAKE=0
LAST_TICK=$SECONDS
tick() {
    local d=$((SECONDS - LAST_TICK))
    LAST_TICK=$SECONDS
    if [[ $d -lt 0 || $d -gt 15 ]]; then d=1; fi
    AWAKE=$((AWAKE + d))
}

STOP=0
check_parent() {  # 終端機視窗已關閉，或外層腳本已被終止
    case "$(ps -p "$PARENT_PID" -o stat= 2>/dev/null)" in ""|Z*) STOP=1 ;; esac
}

pause() {
    local until=$((AWAKE + $1))
    while [[ $STOP -eq 0 && $AWAKE -lt $until ]]; do
        sleep 1
        tick
        check_parent
    done
}

dns_of() {
    networksetup -getdnsservers "$1" 2>/dev/null </dev/null |
        grep -E '^[0-9A-Fa-f:.]+(%[[:alnum:]]+)?$' | tr '\n' ' ' | sed 's/ $//'
}

save_dns() {
    networksetup -listallnetworkservices </dev/null | LC_ALL=C sed -e 1d -e 's/^\*//' |
        while IFS= read -r service; do
            printf '%s\t%s\n' "$service" "$(dns_of "$service")"
        done > "$1/dns"
}

env_value() { ( . "$1/env"; eval "printf '%s' \"\${$2:-}\"" ) 2>/dev/null; }

# vpnc-script 只會清除「目前使用中」那個網路服務的 DNS；斷線當下沒有網路，或已換到別的
# 網路時，學校的 DNS 會留在原本的服務上。這裡逐一改回連線前的設定。
restore_dns() {
    local vpn service old now
    vpn="$(env_value "$1" INTERNAL_IP4_DNS)"
    [[ -n "$vpn" && -s "$1/dns" ]] || return 0
    while IFS=$'\t' read -r service old; do
        if [[ "$old" == "$vpn" ]]; then old=""; fi  # 上次留下的學校 DNS，不是使用者的設定
        now="$(dns_of "$service")"
        if [[ "$now" != "$old" ]] && [[ -z "$now" || "$now" == "$vpn" ]]; then
            # shellcheck disable=SC2086  # 每個位址是一個參數
            networksetup -setdnsservers "$service" ${old:-Empty} </dev/null
        fi
    done < "$1/dns"
}

# 只刪經由閘道通往 VPN 伺服器的靜態主機路由，也就是 vpnc-script 加的那一條。
delete_gateway_route() {
    local family="-inet"
    case "$1" in
        "") return 0 ;;
        *:*) family="-inet6" ;;
    esac
    if netstat -rn -f "${family#-}" 2>/dev/null |
        awk -v ip="$1" '$1 == ip && $3 ~ /G/ && $3 ~ /H/ && $3 ~ /S/ { found = 1 } END { exit !found }'; then
        route -n delete "$family" -host "$1" >/dev/null 2>&1
    fi
    return 0
}

is_openconnect() {
    local name
    [[ "$1" =~ ^[0-9]+$ ]] || return 1
    name="$(ps -p "$1" -o comm= 2>/dev/null)"
    [[ "${name##*/}" == openconnect* ]]
}

stop_openconnect() {
    local pid="$1" until again
    kill -INT "$pid" 2>/dev/null
    tick
    until=$((AWAKE + STOP_SECONDS))
    again=$((AWAKE + STOP_SECONDS / 2))
    while kill -0 "$pid" 2>/dev/null; do
        if [[ $AWAKE -ge $until ]]; then
            say "[警告] OpenConnect 在 ${STOP_SECONDS} 秒內沒有結束，強制終止；網路設定由本腳本還原。"
            kill -KILL "$pid" 2>/dev/null
            # 卡在網路設定時，設定腳本也要一起結束；它自成一個行程群組。
            pid="$(cat "$2/hook.pid" 2>/dev/null)"
            if [[ "$pid" =~ ^[0-9]+$ ]] && ps -p "$pid" -o command= | grep -qF "$2/hook"; then
                kill -KILL -- "-$(ps -p "$pid" -o pgid= | tr -d ' ')" 2>/dev/null
            fi
            break
        fi
        if [[ $AWAKE -ge $again ]]; then
            kill -INT "$pid" 2>/dev/null  # 登出沒有回應：第二次會取消登出，直接還原網路設定
            again=$until
        fi
        sleep 1
        tick
    done
}

# 執行還原，最多等 30 秒，卡住時不會讓整個程式停在這裡。
restore_with_script() {
    local pid i=0
    set -m
    ( . "$1/env"; TUNDEV="$2"; reason=disconnect; export TUNDEV reason; exec "$NTUT_VPNC_SCRIPT" ) >/dev/null 2>&1 </dev/null &
    pid=$!
    set +m
    while kill -0 "$pid" 2>/dev/null && [[ $i -lt 150 ]]; do sleep 0.2; i=$((i + 1)); done
    kill -KILL -- "-$pid" 2>/dev/null
}

# 一輪連線結束後：OpenConnect 沒有還原的網路設定，在這裡補做。
finish_session() {
    local dir="$1" i=0 tundev address
    if [[ -s "$dir/env" ]]; then
        while [[ $i -lt 10 ]] && grep -Eqx 'disconnect( .*)?' "$dir/events" && ! grep -q '^disconnect\.done' "$dir/events" &&
            kill -0 "$(cat "$dir/hook.pid" 2>/dev/null)" 2>/dev/null; do
            sleep 1
            i=$((i + 1))
        done
        if ! grep -q '^disconnect\.done' "$dir/events"; then
            tundev="$(env_value "$dir" TUNDEV)"
            address="$(env_value "$dir" INTERNAL_IP4_ADDRESS)"
            # 介面已消失，編號可能被其他 VPN 拿去用；不是自己的就不要動到它。
            if ifconfig "$tundev" 2>/dev/null | grep -qF "inet $address "; then :; else tundev="utun-ntut"; fi
            restore_with_script "$dir" "$tundev"
        fi
        delete_gateway_route "$(env_value "$dir" VPNGATEWAY)"
        restore_dns "$dir"
        dscacheutil -flushcache
        killall -HUP mDNSResponder 2>/dev/null
    fi
    rm -rf "$dir"
}

# 帳密被拒或憑證有問題。只檢查登入階段（getconfig.esp 之前）的輸出：登入成功之後，cookie
# 失效或網卡建立失敗時也會出現 rejected、Invalid user name，那不是帳密錯誤。
login_rejected() (
    export LC_ALL=C  # 逐位元組比對；訊息裡有不合 UTF-8 的字元時 sed 才不會中途停止
    local who='(user(name)?|password|passcode|credentials?|account|login)' b='([^[:alnum:]_]|$)' a='(^|[^[:alnum:]_])'
    local bad='(invalid|incorrect|wrong|denied|rejected|locked|disabled|expired)'
    sed '/getconfig\.esp/,$d' "$1" | grep -v 'Session authentication will expire' | grep -Eiq \
        -e "${a}${bad}([^[:alnum:]_].*)?[^[:alnum:]_]${who}${b}" \
        -e "${a}${who}([^[:alnum:]_].*)?[^[:alnum:]_]${bad}${b}" \
        -e "${a}(authentication|login|auth) (failed|failure|error)" \
        -e "HTTP/1\.[01] 40[13]${b}" -e "${a}40[13] (Unauthorized|Forbidden)" \
        -e 'User input required in non-interactive mode' \
        -e 'certificate.*(fail|invalid|untrusted|not trusted|expired|revoked|mismatch|does not match)' \
        -e 'verif[[:alnum:]_]* failed' -e '--servercert'
)

# 伺服器連不上或沒有正常回應（例如斷網、維護中）：只送過登入前的查詢（prelogin.esp）就失敗，
# 密碼還沒送出。憑證有問題時也會出現 Failed to open HTTPS，要先用 login_rejected 排除。
server_unreachable() (
    export LC_ALL=C
    { [[ $FORCED -eq 1 ]] || grep -Eq \
        -e 'Failed to connect to host |getaddrinfo failed for host |Failed to open HTTPS connection to ' \
        -e 'Failed to (read from|write to) [^ ]+ socket|Error (reading|fetching) HTTP response|Failed to parse HTTP response' \
        -e 'HTTP/1\.[01] 5[0-9][0-9]([^0-9]|$)|Unexpected (5[0-9][0-9] result|empty response body) ' "$1"; } &&
        grep -Eq '(GET|POST) https://[^ ]*/prelogin\.esp' "$1" &&
        ! grep -E '(GET|POST) https://' "$1" | grep -Evq '/prelogin\.esp'
)

tunnel_usable() {
    local seconds
    CONNECTED_AT=$1
    if [[ -n "$OUTAGE_SINCE" ]]; then
        seconds=$(($1 - OUTAGE_SINCE))
        if [[ $seconds -lt 0 ]]; then seconds=0; fi
        if [[ $REKEYING -eq 1 ]]; then
            say "[資訊] 金鑰已更換，通道中斷約 ${seconds} 秒。"
        else
            say "[資訊] 通道已恢復，中斷約 ${seconds} 秒。"
        fi
    fi
    OUTAGE_SINCE="" REKEYING=0
}

count_rekeys() { LC_ALL=C grep -c 'GlobalProtect rekey due' "$SESSION/output"; }

read_events() {
    local event at
    while read -r event at <&5; do
        # 事件最多晚 2 秒才讀到，要換算成實際發生時的清醒時間。
        at=$(($(date +%s) - at))
        if [[ $at -lt 0 || $at -gt 15 ]]; then at=0; fi
        at=$((AWAKE - at))
        case "$event" in
            connect.done)
                CONNECTED=1
                EVER_CONNECTED=1
                say "[資訊] VPN 隧道已建立。按 Ctrl+C 斷線。"
                tunnel_usable "$at"
                ;;
            connect.failed) SETUP_FAILED=1 ;;
            attempt-reconnect)
                if [[ -z "$RECOVERING_SINCE" ]]; then
                    RECOVERING_SINCE=$at
                    OUTAGE_SINCE=$at
                    if [[ $(count_rekeys) -gt $REKEYS ]]; then REKEYING=1; fi
                elif [[ $REKEYING -eq 1 ]]; then
                    REKEYING=0  # 換金鑰時第一次沒連上，就是真的中斷了
                else
                    continue
                fi
                if [[ $REKEYING -eq 0 ]]; then
                    LOST=1
                elif [[ $ENDED -eq 0 ]]; then
                    say "[資訊] 學校定期更換金鑰，正在重建通道。"
                fi
                ;;
            reconnect.done)
                RECOVERING_SINCE="" LOST=0
                REKEYS=$(count_rekeys)
                tunnel_usable "$at"
                ;;
            disconnect)
                if [[ $CONNECTED -eq 1 && -z "$OUTAGE_SINCE" ]]; then OUTAGE_SINCE=$at; fi
                ;;
        esac
    done
}

# 通道中斷幾秒還沒恢復才警告。登入每 4 小時到期一次，OpenConnect 那時會立刻放棄重連。
warn_if_lost() {
    if [[ $LOST -eq 0 || $((AWAKE - RECOVERING_SINCE)) -lt $WARN_SECONDS ]]; then return; fi
    LOST=0
    if ! LC_ALL=C grep -q 'Cookie is no longer valid' "$SESSION/output"; then
        say "[警告] 通道中斷，OpenConnect 正在重新連線。"
    fi
}

# 執行一輪 OpenConnect，直到它結束。結果放在 CONNECTED、STABLE、FORCED 和 $SESSION/output。
run_session() {
    local pid="" job i=0 started
    tick
    started=$AWAKE
    SESSION_NUMBER=$((SESSION_NUMBER + 1))
    SESSION="$STATE_DIR/session-$SESSION_NUMBER"
    CONNECTED=0 STABLE=0 FORCED=0 SETUP_FAILED=0 CONNECTED_AT=0 RECOVERING_SINCE=""
    REKEYS=0 REKEYING=0 LOST=0 ENDED=0
    mkdir "$SESSION" || return 1
    : > "$SESSION/events"
    : > "$SESSION/output"
    save_dns "$SESSION"
    exec 5< "$SESSION/events"

    # OpenConnect 在每個階段呼叫這支腳本；它記下階段，再交給原本的 vpnc-script。
    cat > "$SESSION/hook" <<'HOOK'
#!/bin/sh
echo $$ > "$NTUT_SESSION/hook.pid"
echo "$reason $(date +%s)" >> "$NTUT_SESSION/events"
if [ "$reason" = connect ]; then
    export -p > "$NTUT_SESSION/env"
    # 先前留下的路由會讓 vpnc-script 加不上新的，通往學校的流量就會走到舊閘道。
    . "$NTUT_SESSION/functions"
    delete_gateway_route "$VPNGATEWAY"
fi
"$NTUT_VPNC_SCRIPT"
result=$?
if [ "$reason" = connect ] && [ $result -ne 0 ]; then
    echo "connect.failed $(date +%s)" >> "$NTUT_SESSION/events"
else
    echo "$reason.done $(date +%s)" >> "$NTUT_SESSION/events"
fi
exit $result
HOOK
    chmod 700 "$SESSION/hook"
    declare -f delete_gateway_route > "$SESSION/functions"

    # set -m：OpenConnect 自成一個行程群組，按 Ctrl+C 時只由監控程式通知它一次；
    # 收到兩次會取消登出。
    # --no-dtls：學校定期重新交換金鑰時，ESP/UDP 通道可能中斷數分鐘，TLS 通道不會。
    set -m
    (
        # 訊息用英文才能判斷原因；字元編碼要是 UTF-8，密碼有非英文字元時才不會轉換失敗。
        unset LC_ALL LANGUAGE
        export NTUT_SESSION="$SESSION" NTUT_VPNC_SCRIPT="$VPNC_SCRIPT" LANG=C LC_MESSAGES=C LC_CTYPE=en_US.UTF-8
        /bin/sh -c 'echo $$ > "$NTUT_SESSION/pid"; exec "$@"' sh "$OPENCONNECT_BIN" \
            --protocol=gp --usergroup=gateway --user="$VPN_USER" --no-dtls --timestamp \
            --passwd-on-stdin --non-inter --script="'$SESSION/hook'" "$VPN_HOST" \
            < <(printf '%s\n' "$PASSWORD") 2>&1 |
            LC_ALL=C sed -l -E "$MASK" | tee "$SESSION/output"
    ) &
    job=$!
    set +m

    while [[ -z "$pid" && $i -lt 50 ]]; do
        pid="$(cat "$SESSION/pid" 2>/dev/null)"
        if [[ -z "$pid" ]]; then sleep 0.1; fi
        i=$((i + 1))
    done

    while [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; do
        tick
        check_parent
        read_events
        warn_if_lost
        if [[ $STOP -eq 1 ]]; then
            say "[資訊] 正在斷線並還原網路設定，請稍候..."
            stop_openconnect "$pid" "$SESSION"
            break
        fi
        if [[ $CONNECTED -eq 0 ]] && [[ $SETUP_FAILED -eq 1 || $((AWAKE - started)) -ge $CONNECT_SECONDS ]]; then
            if [[ $SETUP_FAILED -eq 1 ]]; then
                say "[錯誤] 設定 VPN 的路由或 DNS 失敗，請看上方訊息。"
            else
                say "[警告] ${CONNECT_SECONDS} 秒內沒有完成連線，停止這一次。"
            fi
            FORCED=1
            stop_openconnect "$pid" "$SESSION"
            break
        fi
        if [[ $CONNECTED -eq 1 && $STABLE -eq 0 && -z "$RECOVERING_SINCE" && $((AWAKE - CONNECTED_AT)) -ge $STABLE_SECONDS ]]; then
            STABLE=1
            FAILURES=0
            say "[資訊] 連線已穩定 ${STABLE_SECONDS} 秒，失敗次數歸零。"
        fi
        if [[ -n "$RECOVERING_SINCE" && $((AWAKE - RECOVERING_SINCE)) -ge $RECOVER_SECONDS ]]; then
            say "[警告] OpenConnect ${RECOVER_SECONDS} 秒內沒有重連成功，改為重新登入。"
            FORCED=1
            stop_openconnect "$pid" "$SESSION"
            break
        fi
        if [[ $STABLE -eq 1 && -z "$RECOVERING_SINCE" ]]; then sleep 2; else sleep 1; fi
    done

    # 等輸出全部寫完再判斷原因。
    i=0
    while kill -0 "$job" 2>/dev/null && [[ $i -lt 50 ]]; do sleep 0.1; i=$((i + 1)); done
    tick
    ENDED=1
    read_events
    exec 5<&-
}

supervise() {
    local delay try unreachable=0 unreachable_since=0 waited rejected other
    PARENT_PID="$1" OPENCONNECT_BIN="$2" VPNC_SCRIPT="$3"
    PATH="/usr/bin:/bin:/usr/sbin:/sbin"
    FAILURES=0 EVER_CONNECTED=0 SESSION_NUMBER=0 OUTAGE_SINCE=""
    umask 077
    cd / || return 1
    trap 'STOP=1' INT TERM HUP QUIT
    trap '' PIPE  # 視窗關閉後仍要能把清理做完
    IFS= read -r PASSWORD
    exec </dev/null

    # OpenConnect 會印出登入 cookie 等內容；畫面和紀錄都不留，帳號也不留。
    MASK='s/([[:alnum:]_-]*([Cc][Oo][Oo][Kk][Ii][Ee]|[Tt][Oo][Kk][Ee][Nn])[[:alnum:]_-]*"?[=:] *"?)[^[:space:]&"]+/\1***/g'
    MASK="$MASK"'; s/(Invalid cookie).*/\1 ***/; s/(argument value arg\[[0-9]+\]=).*/\1***/; s#(https?://[^[:space:]?]+\?)[^[:space:]]+#\1***#g; s/[0-9A-Fa-f]{32,}/***/g'
    MASK="$MASK; s/(^|[^[:alnum:]])${VPN_USER//./\\.}(\$|[^[:alnum:]])/\\1***\\2/g"

    other="$(cat "$STATE_DIR/owner" 2>/dev/null)"
    if [[ "$other" =~ ^[0-9]+$ ]] && ps -p "$other" -o command= 2>/dev/null | grep -q -e '--supervise'; then
        say "[錯誤] 已經有一個 NTUT VPN 在執行，請先在那個視窗按 Ctrl+C 斷線。"
        return 1
    fi
    mkdir -p "$STATE_DIR" && chmod 700 "$STATE_DIR" && echo $$ > "$STATE_DIR/owner" || return 1

    # 上次沒有正常結束（例如斷電）時留下的連線與網路設定
    for try in "$STATE_DIR"/session-*; do
        if [[ -d "$try" ]]; then
            say "[資訊] 上次沒有正常結束，先還原網路設定。"
            other="$(cat "$try/pid" 2>/dev/null)"
            if is_openconnect "$other"; then stop_openconnect "$other" "$try"; fi
            finish_session "$try"
        fi
    done

    while [[ $STOP -eq 0 ]]; do
        say "[資訊] 建立連線至 ${VPN_HOST}（連續失敗 ${FAILURES}/${MAX_FAILURES}）..."
        run_session
        if [[ $CONNECTED -eq 1 && -z "$OUTAGE_SINCE" ]]; then OUTAGE_SINCE=$AWAKE; fi
        rejected=0 try=0
        if [[ $CONNECTED -eq 0 ]]; then
            if login_rejected "$SESSION/output"; then rejected=1
            elif server_unreachable "$SESSION/output"; then try=1; fi
        fi
        finish_session "$SESSION"
        if [[ $STOP -eq 1 ]]; then break; fi

        if [[ $EVER_CONNECTED -eq 0 ]]; then
            if [[ $rejected -eq 1 ]]; then
                say "[停止] 登入被拒或憑證驗證失敗。請確認帳號（腳本第 7 行）和密碼後重新執行。"
            else
                say "[停止] 第一次連線失敗。請看上方訊息，確認網路後重新執行。"
            fi
            return 1
        fi
        if [[ $rejected -eq 1 ]]; then
            say "[停止] 登入被拒或憑證驗證失敗，不再用同一組密碼重試，避免帳號被鎖定。"
            return 1
        fi

        if [[ $try -eq 1 ]]; then
            if [[ $unreachable -eq 0 ]]; then unreachable_since=$AWAKE; fi
            unreachable=$((unreachable + 1))
            waited=$((AWAKE - unreachable_since))
            if [[ $waited -ge $UNREACHABLE_SECONDS ]]; then
                say "[停止] 學校 VPN 伺服器連不上或沒有正常回應，已超過 $((UNREACHABLE_SECONDS / 60)) 分鐘。請確認網路後重新執行。"
                return 1
            fi
        else
            unreachable=0
            if [[ $STABLE -eq 0 || $FORCED -eq 1 ]]; then FAILURES=$((FAILURES + 1)); fi
            if [[ $FAILURES -ge $MAX_FAILURES ]]; then
                say "[停止] 連續失敗 ${MAX_FAILURES} 次，停止重試。"
                return 1
            fi
        fi

        case $((unreachable > FAILURES ? unreachable : FAILURES)) in
            0) delay=0 ;;
            1) delay=5 ;;
            2) delay=10 ;;
            3) delay=20 ;;
            *) delay=30 ;;
        esac
        if [[ $try -eq 1 ]]; then
            say "[警告] 學校 VPN 伺服器連不上或沒有正常回應，${delay} 秒後再試（已持續 $((waited / 60)) 分鐘，最多 $((UNREACHABLE_SECONDS / 60)) 分鐘）。"
        elif [[ $delay -eq 0 ]]; then
            say "[資訊] VPN 隧道已中斷，立即重新登入。"
        else
            say "[警告] VPN 隧道已中斷，${delay} 秒後重新登入（連續失敗 ${FAILURES}/${MAX_FAILURES}）。"
        fi
        pause "$delay"
    done
    return 0
}

SCRIPT="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"

case "${1:-}" in
    --supervise)
        shift
        supervise "$@"
        RESULT=$?
        PASSWORD=""
        if [[ "$(cat "$STATE_DIR/owner" 2>/dev/null)" == "$$" ]]; then rm -rf "$STATE_DIR"; fi
        exit "$RESULT"
        ;;
esac

# ---------------------------------------------------------------------------
# 3. 使用者看到的部分：以一般使用者身分執行
# ---------------------------------------------------------------------------

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
trap '' TSTP  # 誤按 Ctrl+Z 不會讓程式停住

if [[ ! "$VPN_USER" =~ ^[A-Za-z0-9_.@-]+$ ]]; then
    echo "[錯誤] VPN 帳號未填寫或含有不支援的字元，請用文字編輯器修改本檔第 7 行。"
    exit 1
fi

# 系統授權：明確標示為 Mac 登入密碼
sudo -p "$SUDO_PROMPT" -v || exit 1
trap 'sudo -k' EXIT
echo

# Log 權限與輪替（舊版把上一份叫做 vpn.log.old，按兩下打不開）
if [[ -f "${LOGFILE}.old" ]]; then mv -f "${LOGFILE}.old" "$OLD_LOGFILE"; fi
touch "$LOGFILE"
chmod 600 "$LOGFILE"
if [[ "$(stat -f%z "$LOGFILE" 2>/dev/null || echo 0)" -gt 1048576 ]]; then
    mv -f "$LOGFILE" "$OLD_LOGFILE"
    touch "$LOGFILE"
    chmod 600 "$LOGFILE"
fi
# 舊版留下的 PID 檔、sed 失敗時留下的紀錄暫存檔，以及紀錄裡沒有遮蔽的登入 cookie 和亂碼
rm -f "$HOME"/.\![0-9]*\!vpn.log "$HOME"/.\![0-9]*\!vpn.log.old
for f in "$HOME"/.vpn_ntut_*.pid; do
    if [[ -f "$f" ]] && ! ps -p "$(cat "$f")" >/dev/null 2>&1; then rm -f "$f"; fi
done
for f in "$LOGFILE" "$OLD_LOGFILE"; do
    if [[ ! -f "$f" ]]; then continue; fi
    if LC_ALL=C grep -q 'userauthcookie=[^*]' "$f" 2>/dev/null; then
        LC_ALL=C sed -i '' -E 's/(userauthcookie=)[^[:space:]]+/\1***/g' "$f"
    fi
    # 有不合 UTF-8 的字元時，「文字編輯」會打不開整個檔案。
    if ! iconv -f UTF-8 -t UTF-8 "$f" >/dev/null 2>&1; then
        CLEAN="$(mktemp)" || continue
        iconv -c -f UTF-8 -t UTF-8 "$f" > "$CLEAN" 2>/dev/null
        if [[ "$(wc -l < "$CLEAN")" -eq "$(wc -l < "$f")" ]]; then cat "$CLEAN" > "$f"; fi
        rm -f "$CLEAN"
    fi
done
exec > >(trap '' INT TERM HUP QUIT; exec tee -a "$LOGFILE") 2>&1

echo "=== 北科大 VPN 工具 ==="
date

# 檢查執行檔有沒有損壞（簽章無法證明來源）
OPENCONNECT_BIN="$(command -v openconnect)"
if [[ -z "$OPENCONNECT_BIN" ]]; then
    echo "[錯誤] 找不到 openconnect 執行檔"
    exit 1
fi
SIGNATURE="簽章有效"
if ! REASON="$(LC_ALL=C codesign -v "$OPENCONNECT_BIN" 2>&1)"; then
    # Homebrew 不替 Intel 版簽章，macOS 也不要求；有簽章但已失效的仍然拒絕。
    if [[ "$(uname -m)" == x86_64 && "$REASON" == *"not signed at all"* ]]; then
        SIGNATURE="Intel 版沒有簽章"
    else
        echo "[錯誤] ${OPENCONNECT_BIN} 缺乏有效的 macOS 程式碼簽章！"
        echo "       檔案可能已損壞或被改過，請執行 brew reinstall openconnect 後再試。"
        exit 1
    fi
fi
echo "[資訊] 載入執行檔: ${OPENCONNECT_BIN}（${SIGNATURE}）"

VPNC_SCRIPT="$(LC_ALL=C "$OPENCONNECT_BIN" --version 2>/dev/null | LC_ALL=C sed -n 's/^Default vpnc-script.*: *//p')"
if [[ ! -x "$VPNC_SCRIPT" ]]; then
    echo "[錯誤] 找不到 OpenConnect 的 vpnc-script，請執行 brew reinstall openconnect"
    exit 1
fi

# 密碼只經由管線交給監控程式，不寫入檔案或命令列
IFS= read -r -s -t 60 -p "請輸入 VPN 密碼（限時 60 秒）: " PASSWORD || PASSWORD=""
echo
if [[ -z "$PASSWORD" ]]; then
    echo "[錯誤] 操作逾時或未輸入密碼"
    exit 1
fi
exec 3< <(printf '%s\n' "$PASSWORD")
PASSWORD=""

trap ':' INT QUIT  # Ctrl+C 由監控程式處理；這裡等它把網路設定還原完
sudo -p "$SUDO_PROMPT" /bin/bash "$SCRIPT" --supervise "$$" "$OPENCONNECT_BIN" "$VPNC_SCRIPT" <&3 3<&-
RESULT=$?
exec 3<&-

echo "[結束] VPN 服務已完全終止"
exit "$RESULT"
