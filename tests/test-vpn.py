#!/usr/bin/env python3
# Runs vpn.command in a terminal: test_* with a fake OpenConnect, and real_* with the real
# one against a fake server on this Mac. For a throwaway Mac such as a GitHub runner: it
# needs sudo without a password, replaces openconnect, and changes DNS and /etc/hosts.
import json, os, pty, re, select, shutil, signal, subprocess, sys, time, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = "/tmp/ntut-vpn-test"
STATE = "/private/var/db/ntut-vpn"
VPN_DNS = ["1.1.1.1", "8.8.8.8"]
PASSWORD = r"  p\a's\\s $(x) `y` 密碼  "
failed = 0

def sh(command):
    return subprocess.run(command, shell=True, capture_output=True, text=True).stdout.strip()

def check(name, ok, detail=""):
    global failed
    print(("PASS " if ok else "FAIL ") + name, flush=True)
    if not ok:
        failed += 1
        print("     " + str(detail).replace("\n", "\n     "), flush=True)

SERVICE = sh("networksetup -listallnetworkservices").splitlines()[1].lstrip("*")

def dns():
    out = sh("networksetup -getdnsservers '%s'" % SERVICE)
    return [l for l in out.splitlines() if re.fullmatch(r"[0-9a-fA-F:.]+", l)]

def set_dns(servers):
    sh("sudo networksetup -setdnsservers '%s' %s" % (SERVICE, " ".join(servers) or "Empty"))

def route(address="192.0.2.10"):
    return sh("netstat -rn -f inet | awk '$1 == \"%s\" && $3 ~ /S/'" % address)

def dns_state():
    return sh("scutil --dns | grep -n utun; netstat -rn -f inet | grep '198.51.100'; ifconfig | grep '198.51.100'")

def leftovers():
    return sh("pgrep -fl 'fake-openconnect|bin/openconnect|--supervise'") + sh("sudo ls -d " + STATE + " 2>/dev/null")

class Run:
    def __init__(self, plan, mode="", shell=False, home={}, **limits):
        for name in ("mode", "requests", "plan", "runs", "hooks", "script-calls", "offline", "slow-disconnect", "injected"):
            sh("sudo rm -f %s/%s" % (DIR, name))
        open(DIR + "/plan", "w").write(plan)
        os.chmod(DIR + "/plan", 0o666)
        open(DIR + "/mode", "w").write(mode)
        text = open(HERE + "/../vpn.command", encoding="utf-8").read()
        values = dict(CONNECT_SECONDS=60, STABLE_SECONDS=3, WARN_SECONDS=1, RECOVER_SECONDS=8, STOP_SECONDS=3, UNREACHABLE_SECONDS=3600)
        values.update(limits)
        for name, value in values.items():
            text, n = re.subn(r"(?m)^%s=\d+" % name, "%s=%d" % (name, value), text)
            assert n == 1, name
        text = text.replace('VPN_USER=""', 'VPN_USER="tester"')
        text = re.sub(r"delay=(5|10|20|30) ;;", lambda m: "delay=%d ;;" % (int(m.group(1)) // 5), text)
        open(DIR + "/vpn.command", "w", encoding="utf-8").write(text)
        shutil.rmtree(DIR + "/home", ignore_errors=True)
        os.mkdir(DIR + "/home")
        for name, content in home.items():
            open(DIR + "/home/" + name, "wb").write(content)
        self.out = ""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.environ.update(HOME=DIR + "/home", LANG="zh_TW.UTF-8")
            if shell:
                os.execv("/bin/zsh", ["/bin/zsh", "-f", "-i"])
            os.execv("/bin/bash", ["/bin/bash", DIR + "/vpn.command"])
        if shell:  # the way Terminal runs a .command file
            time.sleep(1)
            os.write(self.fd, ("/bin/bash %s/vpn.command ; exit;\n" % DIR).encode())
        self.until("輸入 VPN 密碼")
        time.sleep(0.3)
        os.write(self.fd, (PASSWORD + "\n").encode())

    def read(self, limit):
        if select.select([self.fd], [], [], limit)[0]:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                data = b""
            self.out += data.decode("utf-8", "replace")
            return bool(data)
        return True

    def until(self, text, limit=40, count=1):
        end = time.time() + limit
        while time.time() < end and self.out.count(text) < count:
            if not self.read(0.2):
                break
        return self.out.count(text) >= count

    def ctrl_c(self):
        try:
            os.write(self.fd, b"\x03")
        except OSError:
            pass  # already ended; the checks after this say so

    def end(self, limit=40):
        end = time.time() + limit
        while time.time() < end:
            self.read(0.1)
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                while select.select([self.fd], [], [], 0.2)[0] and self.read(0):
                    pass
                self.code = os.waitstatus_to_exitcode(status)
                return True
        os.kill(self.pid, signal.SIGKILL)
        self.code = None
        return False

    def runs(self):
        return [json.loads(l) for l in sh("sudo cat %s/runs" % DIR).splitlines()]

    def log(self):
        return open(DIR + "/home/vpn.log", encoding="utf-8", errors="replace").read()

def clean(name, run, before):
    check(name + ": DNS is back to what it was", dns() == before, "%s\n%s" % (dns(), run.out))
    check(name + ": no route to the server is left", not route(), route())
    check(name + ": nothing is left running or on disk", not leftovers(), leftovers() + "\n" + run.out)

def test_hold():
    before = ["9.9.9.9", "149.112.112.112"]  # the user's own DNS
    set_dns(before)
    r = Run("hold")
    check("connects", r.until("隧道已建立"), r.out)
    check("the VPN's DNS is in use", dns() == VPN_DNS, dns())
    check("becomes stable", r.until("連線已穩定"), r.out)
    ps = sh("ps axww -o command | grep -v grep | grep -F \"p\\a\"")
    check("the password is not on a command line", not ps, ps)
    r.ctrl_c()
    check("Ctrl+C ends it", r.end() and r.code == 0, r.out)
    check("Ctrl+C: the closing message is shown and logged", "已完全終止" in r.out and "已完全終止" in r.log(), r.out)
    calls = sh("sudo cat %s/script-calls" % DIR)
    check("the network settings are restored once", calls.count("disconnect") == 1, calls)
    run = r.runs()[0]
    check("the password arrives unchanged", run["password"] == PASSWORD, repr(run["password"]))
    check("TLS only, with time stamps", "--no-dtls" in run["args"] and "--timestamp" in run["args"], run["args"])
    text = r.out + r.log()
    check("login secrets are masked", not re.search("SECRET|0123456789abcdef|tester", text), text)
    check("the password is not in the log", "p\\a" not in r.log(), r.log())
    check("values from the server are never run", not os.path.exists(DIR + "/injected"))
    check("the log is private", oct(os.stat(DIR + "/home/vpn.log").st_mode)[-3:] == "600")
    clean("Ctrl+C", r, before)
    set_dns([])

def test_first_failures():
    for scenario, text in (("badpassword", "登入被拒"), ("badcert", "登入被拒"), ("unreachable", "第一次連線失敗"), ("nodns", "第一次連線失敗")):
        r = Run(scenario + " hold")
        ended = r.end()
        check("first connection, %s: stops after one try" % scenario, ended and r.code == 1 and text in r.out and len(r.runs()) == 1, r.out)
    check("nothing is left after a failed login", not leftovers(), leftovers())

def test_outage():
    r = Run("connect:8 " + "unreachable nodns tlsfail busy " * 2 + "hold")
    ok = r.until("隧道已建立", 90, 2)
    check("an outage longer than 5 tries does not stop it", ok, r.out)
    runs = r.runs()
    check("a stable session is followed by a login at once", runs[1]["at"] - runs[0]["at"] < 8 + 8 and "立即重新登入" in r.out, runs)
    check("failures stay at 0 during an outage", "連續失敗 1/" not in r.out, r.out)
    r.ctrl_c()
    r.end()
    clean("outage", r, [])

def test_outage_limit():
    r = Run("connect:8 " + "unreachable " * 20, UNREACHABLE_SECONDS=6)
    check("an outage past the time limit stops", r.end(60) and r.code == 1 and "已超過" in r.out, r.out)
    clean("outage limit", r, [])

def test_rejected_later():
    for scenario in ("badpassword", "badcert"):
        r = Run("connect:8 %s hold" % scenario)
        check("%s later: stops at once" % scenario, r.end() and r.code == 1 and "不再用同一組密碼" in r.out and len(r.runs()) == 2, r.out)

def test_expired():
    r = Run("expired:1 expired:4 expired:5 hold")
    check("'Invalid user name' from the logout is not a login error", r.until("中斷約", 60, 3), r.out)
    check("an expired login is not shown as reconnecting", "正在重新連線" not in r.out, r.out)
    shown = [int(n) for n in re.findall(r"中斷約 (\d+) 秒", r.out)]
    hooks = [json.loads(l) for l in sh("sudo cat %s/hooks" % DIR).splitlines()]
    lost = [h[1] for h in hooks if h[0] == "attempt-reconnect"]
    back = [h[2] for h in hooks if h[0] == "connect"][1:]
    real = [b - a for a, b in zip(lost, back)]
    check("the time without a tunnel is right", len(shown) == len(real) == 3 and all(abs(s - t) < 2 for s, t in zip(shown, real)), (shown, real))
    r.ctrl_c()
    r.end()
    clean("expired", r, [])

def test_failure_limit():
    r = Run("connect:1 " + "logindrop connect:1 " * 5)
    check("5 failures in a row stop it", r.end(60) and r.code == 1 and "連續失敗 5 次" in r.out and len(r.runs()) == 5, r.out)
    clean("failure limit", r, [])

def test_recover():
    r = Run("recover:2 hold")
    check("a reconnect in time is left alone", r.until("通道已恢復"), r.out)
    time.sleep(5)
    check("... and stays up", len(r.runs()) == 1, r.out)
    r.ctrl_c()
    r.end()
    clean("recover", r, [])

def test_rekey():
    r = Run("rekey hold")
    check("a planned rekey is not shown as a lost tunnel", r.until("金鑰已更換") and "更換金鑰，正在重建" in r.out and "[警告]" not in r.out, r.out)
    check("a drop after it is", r.until("通道已恢復") and r.out.count("正在重新連線") == 1, r.out)
    check("a drop that is over at once gives no warning", r.until("通道已恢復", 40, 2) and r.out.count("正在重新連線") == 1, r.out)
    check("a rekey that needs a second try does", r.until("通道已恢復", 40, 3) and r.out.count("正在重新連線") == 2 and r.out.count("金鑰已更換") == 1, r.out)
    r.ctrl_c()
    r.end()
    clean("rekey", r, [])

def test_stuck():
    r = Run("stuck hold")
    check("a reconnect that hangs is replaced by a new login", r.until("隧道已建立", 40, 2), r.out)
    check("... after killing it", "強制終止" in r.out and "連續失敗 1/5" in r.out, r.out)
    calls = sh("sudo cat %s/script-calls" % DIR)
    check("vpnc-script still gets its disconnect, without someone else's interface", "disconnect utun-ntut" in calls, calls)
    r.ctrl_c()
    r.end()
    clean("stuck", r, [])

def test_stuck_logout():
    before = ["9.9.9.9"]
    set_dns(before)
    r = Run("stucklogout")
    r.until("隧道已建立")
    r.ctrl_c()
    check("a logout that hangs does not block Ctrl+C", r.end(20) and "強制終止" in r.out, r.out)
    clean("stuck logout", r, before)
    set_dns([])

def test_offline():
    r = Run("connect:8 unreachable hold")
    r.until("隧道已建立")
    open(DIR + "/offline", "w").close()
    r.until("伺服器連不上")
    check("DNS is restored even when vpnc-script cannot do it", dns() == [], dns())
    check("... and it connects again", r.until("隧道已建立", 40, 2), r.out)
    r.ctrl_c()
    r.end()
    clean("offline", r, [])

def test_crash():
    r = Run("crash:8 hold")
    check("connects again after OpenConnect crashes", r.until("隧道已建立", 40, 2), r.out)
    r.ctrl_c()
    r.end()
    clean("crash", r, [])

def test_setup():
    r = Run("setupfail hold")
    check("first connection: failing to set the routes stops", r.end() and r.code == 1 and "DNS 失敗" in r.out and "登入被拒" not in r.out and len(r.runs()) == 1, r.out)
    clean("setup fail", r, [])
    r = Run("connect:8 setupfail notun hold")
    check("later: a failed setup or network card is retried", r.until("隧道已建立", 60, 2) and "連續失敗 2/5" in r.out, r.out)
    check("the time without a tunnel is shown", r.until("中斷約"), r.out)
    r.ctrl_c()
    r.end()
    clean("setup retry", r, [])

def test_hanging():
    r = Run("connect:8 setuphang hold", CONNECT_SECONDS=5)
    check("a setup that hangs is stopped and retried", r.until("隧道已建立", 60, 2) and "沒有完成連線" in r.out and "連續失敗 1/5" in r.out, r.out)
    check("... without leaving its script behind", not sh("pgrep -fl 'sleep 7777'"), sh("pgrep -fl 'sleep 7777'"))
    r.ctrl_c()
    r.end()
    clean("hanging setup", r, [])
    r = Run("connect:8 loginhang hold", CONNECT_SECONDS=5)
    check("a server that never answers counts as unreachable", r.until("隧道已建立", 60, 2) and "伺服器連不上" in r.out and "連續失敗 1/" not in r.out, r.out)
    r.ctrl_c()
    r.end()
    clean("hanging login", r, [])

def test_sleep():
    r = Run("connect:8 unreachable unreachable hold", UNREACHABLE_SECONDS=12)
    r.until("伺服器連不上")
    sh("sudo pkill -STOP -f -- --supervise")  # as good as asleep
    time.sleep(17)
    sh("sudo pkill -CONT -f -- --supervise")
    check("time asleep does not use up the retry time", r.until("隧道已建立", 40, 2), r.out)
    # Being frozen also confuses sudo, which real sleep does not do.
    sh("sudo kill -INT $(sudo cat %s/owner)" % STATE)
    r.end()
    clean("sleep", r, [])

def test_ctrl_z():
    r = Run("hold", shell=True)
    r.until("隧道已建立")
    os.write(r.fd, b"\x1a")
    time.sleep(2)
    check("Ctrl+Z does not freeze it", r.until("連線已穩定") and "T" not in sh("ps axo stat,command | grep -e --supervise | grep -v grep | cut -c1-3"), sh("ps axo stat,command | grep -e --supervise"))
    r.ctrl_c()
    check("... and Ctrl+C still works", r.end(), r.out)
    clean("Ctrl+Z", r, [])
    r = Run("hold")
    r.until("隧道已建立")
    os.write(r.fd, b"\x1c")
    check("Ctrl+\\ disconnects too", r.end(), r.out)
    clean("Ctrl+\\", r, [])

def test_old_files():
    cookie = b"not UTF-8: \xa4\xe9\xff\nGlobalProtect login returned portal-userauthcookie=OLDCOOKIE+/=\nother line\n"
    r = Run("badpassword", home={".vpn_ntut_123.pid": b"99999999\n", "vpn.log": cookie, "vpn.log.old": cookie,
                                 ".!123!vpn.log": cookie, ".!456!vpn.log.old": cookie})
    r.end()
    old = open(DIR + "/home/vpn.old.log", "rb").read()
    check("an old log is kept, as valid UTF-8", old.count(b"\n") == 3 and old.decode("utf-8", "ignore").encode() == old, old)
    check("so is the start of the log", r.log().startswith("not UTF-8: \nGlobalProtect"), r.log())
    old = old.decode("utf-8", "replace")
    check("an old version's PID file is removed", not os.path.exists(DIR + "/home/.vpn_ntut_123.pid"))
    check("login cookies in old logs are masked", "OLDCOOKIE" not in r.log() + old and "other line" in r.log() and "other line" in old, r.log() + old)
    files = sorted(os.listdir(DIR + "/home"))
    check("no temporary copy of a log is left", files == ["vpn.log", "vpn.old.log"], files)
    check("text that is not UTF-8 causes no error", "illegal byte" not in r.out and "登入被拒" in r.out, r.out)
    big = "一行紀錄\n".encode() * 90000 + cookie
    r = Run("badpassword", home={"vpn.log": big, "vpn.old.log": b"older\n"})
    r.end()
    old = open(DIR + "/home/vpn.old.log", encoding="utf-8").read()
    check("a log over 1 MB becomes the old log", old.count("一行紀錄\n") == 90000 and "other line" in old and "OLDCOOKIE" not in old and "一行紀錄" not in r.log(), old[-300:])
    check("logs stay private", all(oct(os.stat(DIR + "/home/" + f).st_mode)[-3:] == "600" for f in ("vpn.log", "vpn.old.log")))

def test_signature():
    def start():  # without a terminal it stops at the question for the VPN password
        return sh("HOME=%s /bin/bash %s/vpn.command < /dev/null" % (DIR, DIR))
    text = open(HERE + "/../vpn.command", encoding="utf-8").read()
    open(DIR + "/vpn.command", "w", encoding="utf-8").write(text.replace('VPN_USER=""', 'VPN_USER="tester"'))
    target = sh("PATH=/opt/homebrew/bin:/usr/local/bin command -v openconnect")
    out = start()
    check("a valid signature is accepted", "簽章有效" in out and "未輸入密碼" in out, out)
    with open(target, "a") as f:
        f.write("# changed\n")
    out = start()
    check("a changed openconnect is refused", "缺乏有效" in out and "未輸入密碼" not in out, out)
    os.remove(target)
    with open(target, "w") as f:
        f.write(open(HERE + "/fake-openconnect.py").read())
    os.chmod(target, 0o755)
    out = start()
    if os.uname().machine == "x86_64":
        check("Intel: one without a signature is accepted", "Intel 版沒有簽章" in out and "未輸入密碼" in out, out)
    else:
        check("Apple silicon: one without a signature is refused", "缺乏有效" in out and "未輸入密碼" not in out, out)
    subprocess.check_call(["codesign", "-s", "-", target])

def test_no_user():
    text = open(HERE + "/../vpn.command", encoding="utf-8").read()
    check("the user name is on line 7", text.split("\n")[6].startswith('VPN_USER=""'), text[:300])
    out = sh("/bin/bash '%s/../vpn.command' < /dev/null" % HERE)
    check("a missing user name is reported first", "第 7 行" in out, out)

def test_window_closed():
    for name, shell, close in (("closing the window", True, lambda r: os.close(r.fd)),
                               ("losing the terminal", False, lambda r: os.close(r.fd)),
                               ("killing the script", False, lambda r: os.kill(r.pid, signal.SIGKILL))):
        r = Run("hold", shell=shell)
        r.until("隧道已建立")
        close(r)
        end = time.time() + 20
        while time.time() < end and leftovers():
            time.sleep(0.5)
        clean(name, r, [])
        try:
            os.kill(r.pid, signal.SIGKILL)
        except OSError:
            pass
        os.waitpid(r.pid, 0)

def test_second_copy():
    r = Run("hold hold")
    r.until("隧道已建立")
    fd, pid = r.fd, r.pid
    pid2, fd2 = pty.fork()
    if pid2 == 0:
        os.environ.update(HOME=DIR + "/home", LANG="zh_TW.UTF-8")
        os.execv("/bin/bash", ["/bin/bash", DIR + "/vpn.command"])
    first, r.fd, r.pid, r.out = r.out, fd2, pid2, ""
    r.until("VPN 密碼")
    time.sleep(0.3)
    os.write(fd2, b"x\n")
    check("a second copy is refused", r.end() and "已經有一個" in r.out and len(r.runs()) == 1, r.out)
    r.fd, r.pid = fd, pid
    check("... and the first one keeps its connection", dns() == VPN_DNS and "--supervise" in leftovers(), leftovers())
    r.ctrl_c()
    r.end()
    clean("second copy", r, [])

def test_power_loss():
    before = ["9.9.9.9"]
    set_dns(before)
    r = Run("hold")
    r.until("隧道已建立")
    sh("sudo pkill -9 -f -- --supervise; sudo pkill -9 -f passwd-on-stdin")
    r.end()
    check("after a power loss the VPN's DNS is still set", dns() == VPN_DNS, dns())
    r = Run("unreachable")
    check("the next start repairs it", r.end() and "上次沒有正常結束" in r.out, r.out)
    clean("power loss", r, before)
    set_dns([])

# ---- The real OpenConnect, vpnc-script and utun interface ----

def mode(text):
    open(DIR + "/mode", "w").write(text)

def requests():
    return sh("cat %s/requests" % DIR)

def real_clean(name, run, before=[]):
    check(name + ": no route to the server is left", not route("10.99.0.1"), route("10.99.0.1"))
    check(name + ": DNS is back to what it was", dns() == before, "%s\n%s" % (dns(), run.out))
    check(name + ": no VPN interface, route or DNS entry is left", not dns_state(), dns_state())
    check(name + ": nothing is left running or on disk", not leftovers(), leftovers() + "\n" + run.out)

def real_connect():
    before = ["9.9.9.9", "149.112.112.112"]
    set_dns(before)
    r = Run("")
    check("real: connects", r.until("隧道已建立"), r.out + requests())
    check("real: the VPN's DNS, route and address are set", dns() == VPN_DNS and "198.51.100" in dns_state(), "%s %s" % (dns(), dns_state()))
    check("real: the server is reached outside the tunnel", "UGHS" in route("10.99.0.1"), sh("netstat -rn -f inet"))
    check("real: TLS only", "ESP disabled" in r.out or "DTLS disabled" in r.out, r.out)
    check("real: becomes stable", r.until("連線已穩定"), r.out)
    r.ctrl_c()
    check("real: Ctrl+C ends it", r.end() and r.code == 0 and "強制終止" not in r.out, r.out)
    check("real: logs out", "logout.esp" in requests() and "Logout successful" in r.out, r.out + requests())
    check("real: login secrets are masked", "SECRET" not in r.out + r.log(), r.out)
    real_clean("real", r, before)
    set_dns([])

def real_rejected():
    r = Run("", "badpassword")
    check("real: a wrong password is sent once", r.end() and "登入被拒" in r.out and requests().count(" login.esp") == 1, r.out + requests())
    real_clean("real wrong password", r)
    check("real: the password arrives unchanged", urllib.parse.unquote(requests().split(" password ")[1].split("\n")[0]) == PASSWORD, requests())
    sh("sudo cp %s/cert.pem.saved %s" % (DIR, TRUST))
    r = Run("")
    check("real: an untrusted certificate stops before the login", r.end() and "登入被拒" in r.out and " login.esp" not in requests(), r.out + requests())
    sh("sudo sh -c 'cat %s/server.pem >> %s'" % (DIR, TRUST))

def real_expired():
    r = Run("")
    r.until("連線已穩定")
    mode("expired")
    check("real: logs in again after the server ends the session", r.until("隧道已建立", 40, 2), r.out + requests())
    check("real: ... without counting a failure", "連續失敗 1/" not in r.out, r.out)
    r.ctrl_c()
    r.end()
    real_clean("real expired", r)

def real_outage():
    r = Run("", RECOVER_SECONDS=8)
    r.until("連線已穩定")
    mode("down")
    check("real: notices the lost tunnel", r.until("正在重新連線", 60), r.out)
    check("real: gives up on OpenConnect's own reconnect", r.until("改為重新登入", 60), r.out)
    check("real: an unreachable server is recognized", r.until("伺服器連不上", 60, 2), r.out)
    check("real: DNS is normal during the outage", dns() == [], dns())
    hosts("")
    check("real: a failed name lookup counts as unreachable too", r.until("getaddrinfo failed", 90) and r.until("伺服器連不上", 60, r.out.count("伺服器連不上") + 1), r.out)
    hosts()
    mode("")
    check("real: connects again once the server is back", r.until("隧道已建立", 60, 2), r.out + requests())
    r.ctrl_c()
    r.end()
    real_clean("real outage", r)

def real_busy():
    r = Run("", RECOVER_SECONDS=8)
    r.until("連線已穩定")
    mode("drop busy")
    check("real: a server under maintenance is tried again", r.until("伺服器連不上", 60, 2) and "503" in r.out, r.out + requests())
    mode("drop tlsfail")
    check("real: so is one that drops the TLS connection", r.until("SSL connection failure", 60) and r.until("伺服器連不上", 60, r.out.count("伺服器連不上") + 2), r.out + requests())
    check("real: ... without sending the password", requests().count(" login.esp") == 1, requests())
    mode("")
    check("real: connects once the maintenance is over", r.until("隧道已建立", 60, 2), r.out + requests())
    r.ctrl_c()
    r.end()
    real_clean("real busy", r)

def real_rekey():
    r = Run("", "rekey", RECOVER_SECONDS=30)
    check("real: a rekey keeps the session", r.until("金鑰已更換", 60) and "正在重新連線" not in r.out, r.out + requests())
    check("real: ... with one login", requests().count(" login.esp") == 1, requests())
    r.ctrl_c()
    r.end()
    real_clean("real rekey", r)

def real_hung_logout():
    before = ["9.9.9.9"]
    set_dns(before)
    r = Run("")
    r.until("隧道已建立")
    mode("hanglogout")
    r.ctrl_c()
    check("real: a hanging logout does not block Ctrl+C", r.end(30) and "Logout failed" in r.out and "強制終止" not in r.out, r.out)
    real_clean("real hanging logout", r, before)
    set_dns([])

def real_repair():
    r = Run("")
    r.until("隧道已建立")
    sh("sudo pkill -9 -f -- --supervise")
    r.end()
    check("real: OpenConnect and its settings outlive a killed helper", "openconnect" in leftovers() and dns() == VPN_DNS, leftovers())
    r = Run("", "badpassword")
    check("real: the next start stops it and restores everything", r.end() and "上次沒有正常結束" in r.out, r.out)
    real_clean("real repair", r)

def real_killed():
    r = Run("")
    r.until("連線已穩定")
    sh("sudo pkill -9 -x openconnect")
    check("real: connects again after OpenConnect is killed", r.until("隧道已建立", 40, 2), r.out)
    os.close(r.fd)
    end = time.time() + 20
    while time.time() < end and leftovers():
        time.sleep(0.5)
    os.waitpid(r.pid, 0)
    real_clean("real closed window", r)

def hosts(line="10.99.0.1 vpn.ntut.edu.tw"):
    sh("sudo sed -i '' '/vpn.ntut.edu.tw/d' /etc/hosts; echo '%s' | sudo tee -a /etc/hosts" % line)
    sh("sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder")

def setup_real():
    global TRUST
    prefix = sh("brew --prefix")
    TRUST = os.path.realpath(prefix + "/etc/ca-certificates/cert.pem")
    shutil.copy(TRUST, DIR + "/cert.pem.saved")
    sh("cd %s && openssl req -x509 -newkey rsa:2048 -nodes -days 2 -keyout key.pem -out server.pem -subj /CN=vpn.ntut.edu.tw "
       "-addext subjectAltName=DNS:vpn.ntut.edu.tw -addext basicConstraints=critical,CA:TRUE" % DIR)
    sh("sudo sh -c 'cat %s/server.pem >> %s'" % (DIR, TRUST))
    # The school's own name server is never asked, so nothing here can reach the real server.
    sh("sudo mkdir -p /etc/resolver; echo 'nameserver 127.0.0.9' | sudo tee /etc/resolver/tw")
    hosts()
    # The server's address is outside this Mac, as far as the routing table knows.
    open(DIR + "/pf.conf", "w").write(
        "rdr pass on lo0 inet proto tcp from any to 10.99.0.1 port 443 -> 127.0.0.1 port 4443\n"
        "pass out route-to (lo0 127.0.0.1) inet proto tcp from any to 10.99.0.1 port 443 keep state\n")
    print(sh("sudo pfctl -e -f %s/pf.conf 2>&1" % DIR))
    subprocess.Popen([sys.executable, HERE + "/fake-server.py", DIR, "127.0.0.1", DIR + "/server.pem", DIR + "/key.pem"])
    time.sleep(1)

def main():
    shutil.rmtree(DIR, ignore_errors=True)
    os.mkdir(DIR)
    os.chmod(DIR, 0o777)
    names = sys.argv[1:] or [n for n in globals() if n.startswith("test_")]
    if names[0].startswith("real_"):
        setup_real()
    else:
        setup_fake()
    for name in names:
        print("== " + name, flush=True)
        start = time.time()
        globals()[name]()
        print("   %.0f s" % (time.time() - start), flush=True)
    print("%d failed" % failed)
    sys.exit(1 if failed else 0)

def setup_fake():
    open(DIR + "/service", "w").write(SERVICE)
    shutil.copy(HERE + "/fake-vpnc-script", DIR + "/vpnc-script")
    os.chmod(DIR + "/vpnc-script", 0o755)
    target = "/opt/homebrew/bin/openconnect" if os.path.isdir("/opt/homebrew/bin") else "/usr/local/bin/openconnect"
    assert not os.path.exists(target), target + " exists; run this on a throwaway Mac"
    shutil.copy(HERE + "/fake-openconnect.py", target)
    os.chmod(target, 0o755)
    subprocess.check_call(["codesign", "-s", "-", target])

main()
