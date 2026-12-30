#!/usr/bin/env python3
# Stands in for openconnect. Each run takes the next scenario from $PLAN and calls the
# --script hook the way OpenConnect does. It never connects anywhere.
import json, os, signal, subprocess, sys, time

DIR = "/tmp/ntut-vpn-test"
GATEWAY = "192.0.2.10"

if "--version" in sys.argv:
    print("OpenConnect version v9.21")
    print("Default vpnc-script (override with --script): " + DIR + "/vpnc-script")
    sys.exit(0)

stopped = []
signal.signal(signal.SIGINT, lambda *_: stopped.append(1))
signal.signal(signal.SIGHUP, lambda *_: stopped.append(1))
signal.signal(signal.SIGPIPE, signal.SIG_IGN)
password = sys.stdin.readline().rstrip("\n")
script = [a for a in sys.argv if a.startswith("--script=")][0][len("--script="):]
plan = open(DIR + "/plan").read().split()
scenario, seconds = (plan.pop(0).split(":") + ["0"])[:2] if plan else ("badpassword", "0")
open(DIR + "/plan", "w").write(" ".join(plan))
with open(DIR + "/runs", "a") as f:
    f.write(json.dumps({"scenario": scenario, "at": time.time(), "args": sys.argv[1:], "password": password}) + "\n")

env = dict(os.environ, VPNGATEWAY=GATEWAY, TUNDEV="utun99", VPNPID=str(os.getpid()),
           INTERNAL_IP4_ADDRESS="198.51.100.7", INTERNAL_IP4_DNS="1.1.1.1 8.8.8.8",
           CISCO_BANNER='a "quoted" $(touch /tmp/ntut-vpn-test/injected) `id` value')

def say(text):
    print(text, flush=True)

def hook(reason):
    start = time.time()
    subprocess.call(["/bin/sh", "-c", script], env=dict(env, reason=reason), start_new_session=True)
    with open(DIR + "/hooks", "a") as f:
        f.write(json.dumps([reason, start, time.time()]) + "\n")

def wait(limit):
    end = time.time() + limit
    while time.time() < end and not stopped:
        time.sleep(0.05)

def finish(code):
    hook("disconnect")
    say("User cancelled (SIGINT/SIGTERM); exiting." if stopped else "Session terminated by server; exiting.")
    sys.exit(0 if stopped else code)

say("POST https://vpn.ntut.edu.tw/ssl-vpn/prelogin.esp?tmp=tmp&clientVer=4100")
sys.stdout.buffer.write(b"Message from the server that is not UTF-8: \xa4\xe9\xff\n")
sys.stdout.flush()
if scenario == "unreachable":
    say("Failed to connect to host vpn.ntut.edu.tw")
    say("Failed to open HTTPS connection to vpn.ntut.edu.tw")
    say("Failed to complete authentication")
    sys.exit(1)
if scenario == "tlsfail":
    say("SSL connection failure: The TLS connection was non-properly terminated.")
    say("Failed to open HTTPS connection to vpn.ntut.edu.tw")
    say("Failed to complete authentication")
    sys.exit(1)
if scenario == "busy":         # under maintenance
    say("Got HTTP response: HTTP/1.1 503 Service Unavailable")
    say("Unexpected 503 result from server")
    say("Failed to complete authentication")
    sys.exit(1)
if scenario == "loginhang":    # connected, but the server never answers
    wait(3600)
    sys.exit(1)
if scenario == "nodns":
    say("getaddrinfo failed for host 'vpn.ntut.edu.tw': nodename nor servname provided, or not known")
    say("Failed to complete authentication")
    sys.exit(1)
if scenario == "badcert":
    say('Certificate from VPN server "vpn.ntut.edu.tw" failed verification.')
    say("Failed to open HTTPS connection to vpn.ntut.edu.tw")
    say("Failed to complete authentication")
    sys.exit(1)
say("POST https://vpn.ntut.edu.tw/ssl-vpn/login.esp")
if scenario == "badpassword":
    say("Authentication failure: Invalid username or password")
    say("User input required in non-interactive mode")
    say("Failed to complete authentication")
    sys.exit(1)
if scenario == "logindrop":  # lost after the password was sent
    say("Failed to connect to host vpn.ntut.edu.tw")
    say("Failed to complete authentication")
    sys.exit(1)
say("GlobalProtect login returned portal-userauthcookie=SECRETCOOKIE+/value==")
say("GlobalProtect login returned unexpected argument value arg[20]=SECRETARG")
say("GlobalProtect login returned user=tester")
say("authcookie=0123456789abcdef0123456789abcdef")
hook("pre-init")
if scenario == "notun":        # what follows a network card failure is not a login error
    say("POST https://vpn.ntut.edu.tw/ssl-vpn/getconfig.esp")
    say("Set up tun device failed")
    say("Invalid user name")
    say("Cookie was rejected by server; exiting.")
    sys.exit(2)
if scenario in ("setupfail", "setuphang"):
    env["FAKE_SETUP"] = scenario
hook("connect")
say("Configured as 198.51.100.7, with SSL connected and ESP disabled")
if scenario == "connect":      # the server ends the session
    wait(float(seconds)); finish(1)
if scenario == "expired":      # logout reports an "Invalid user name" that is not a login error
    wait(float(seconds))
    hook("attempt-reconnect")
    say("Cookie is no longer valid, ending session")
    say("Invalid user name")
    say("Logout failed.")
    hook("disconnect")
    say("Cookie was rejected by server; exiting.")
    sys.exit(2)
if scenario == "recover":      # OpenConnect reconnects by itself
    wait(1); hook("attempt-reconnect"); wait(float(seconds)); hook("reconnect")
    wait(3600); finish(0)
if scenario == "rekey":        # a planned rekey, a drop, and a rekey that does not work at once
    wait(1); say("GlobalProtect rekey due"); hook("attempt-reconnect"); hook("reconnect")
    wait(4); hook("attempt-reconnect"); wait(3); hook("reconnect")
    wait(4); hook("attempt-reconnect"); hook("reconnect")
    wait(4); say("GlobalProtect rekey due"); hook("attempt-reconnect"); wait(1); hook("attempt-reconnect"); wait(3); hook("reconnect")
    wait(3600); finish(0)
if scenario == "stuck":        # neither reconnects nor reacts to a signal
    wait(1); hook("attempt-reconnect")
    while True:
        time.sleep(1)
if scenario == "stucklogout":  # hangs in the logout request
    wait(3600)
    while True:
        time.sleep(1)
if scenario == "crash":
    wait(float(seconds)); os.kill(os.getpid(), signal.SIGKILL)
wait(3600)
finish(0)
