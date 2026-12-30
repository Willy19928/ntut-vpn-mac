#!/usr/bin/env python3
# A minimal GlobalProtect gateway for testing the real OpenConnect. $DIR/mode says how it
# behaves; $DIR/requests records what it was asked.
import os, re, socket, ssl, sys, threading, time

DIR, ADDRESS, CERT, KEY = sys.argv[1:]
JNLP = """<?xml version="1.0" encoding="utf-8"?><jnlp><application-desc><argument></argument>
<argument>SECRETAUTH</argument><argument>SECRETPERSIST</argument><argument>portal</argument><argument>tester</argument>
<argument>auth</argument><argument>vsys1</argument><argument>domain</argument><argument></argument><argument></argument>
<argument></argument><argument></argument><argument>tunnel</argument><argument>-1</argument><argument>4100</argument>
<argument>198.51.100.7</argument><argument>SECRETPORTAL</argument><argument></argument><argument></argument>
</application-desc></jnlp>"""
CONFIG = """<response status="success"><ip-address>198.51.100.7</ip-address><netmask>255.255.255.255</netmask>
<gw-address>%s</gw-address><mtu>1400</mtu><timeout>%s</timeout><dns><member>1.1.1.1</member><member>8.8.8.8</member></dns>
<access-routes><member>198.51.100.0/24</member></access-routes>
<ipsec><udp-port>4501</udp-port><ipsec-mode>esp-tunnel</ipsec-mode><enc-algo>aes-128-cbc</enc-algo><hmac-algo>sha1</hmac-algo>
<c2s-spi>0xa5a5a5a5</c2s-spi><s2c-spi>0x5a5a5a5a</s2c-spi>
<akey-s2c><bits>160</bits><val>deadbeefdeadbeefdeadbeefdeadbeefdeadbeef</val></akey-s2c>
<akey-c2s><bits>160</bits><val>deadbeefdeadbeefdeadbeefdeadbeefdeadbee1</val></akey-c2s>
<ekey-s2c><bits>128</bits><val>deadbeefdeadbeefdeadbeefdeadbeef</val></ekey-s2c>
<ekey-c2s><bits>128</bits><val>deadbeefdeadbeefdeadbeefdeadbee1</val></ekey-c2s></ipsec>
<ssl-tunnel-url>/ssl-tunnel-connect.sslvpn</ssl-tunnel-url></response>"""

def mode():
    try:
        return open(DIR + "/mode").read().split()
    except FileNotFoundError:
        return []

def note(text):
    with open(DIR + "/requests", "a") as f:
        f.write("%.1f %s\n" % (time.time(), text))

def client(raw, context):
    try:
        raw.settimeout(60)
        if "tlsfail" in mode():
            return
        conn = context.wrap_socket(raw, server_side=True)
        data = b""
        while True:
            while b"\r\n\r\n" not in data:
                more = conn.recv(65536)
                if not more:
                    return
                data += more
            head, data = data.split(b"\r\n\r\n", 1)
            length = int((re.search(rb"(?i)content-length: *(\d+)", head) or [0, 0])[1])
            while len(data) < length:
                data += conn.recv(65536)
            body, data = data[:length].decode(), data[length:]
            path = head.split()[1].decode().split("?")[0].rsplit("/", 1)[1]
            note(path)
            status, text = "200 OK", "<response status=\"success\"/>"
            if path == "prelogin.esp":
                text = "<prelogin-response><status>Success</status><username-label>Username</username-label><password-label>Password</password-label></prelogin-response>"
            elif path == "login.esp":
                note("password " + body.split("passwd=")[1].split("&")[0])
                text = JNLP
                if "badpassword" in mode():
                    status, text = "512 Custom error", "Invalid username or password"
            elif path == "getconfig.esp":
                text = CONFIG % ("10.99.0.1", "75" if "rekey" in mode() else "10800")
                if "expired" in mode():
                    text = "errors getting SSL/VPN config"
            elif path == "hipreportcheck.esp":
                text = "<response><hip-report-needed>no</hip-report-needed></response>"
            elif path == "logout.esp":
                if "hanglogout" in mode():
                    time.sleep(3600)
                if "expired" in mode():
                    text = "Invalid user name"
                    # The next login gets a new session.
                    open(DIR + "/mode", "w").close()
            elif path == "ssl-tunnel-connect.sslvpn":
                if "expired" in mode():
                    status, text = "502 Bad Gateway", ""
                else:
                    conn.sendall(b"START_TUNNEL")
                    conn.settimeout(0.3)
                    while not {"drop", "expired", "down"} & set(mode()):
                        try:
                            packet = conn.recv(65536)
                            if not packet:
                                return
                            if packet[4:6] == b"\0\0":
                                conn.sendall(packet[:16])
                        except (socket.timeout, ssl.SSLWantReadError):
                            pass
                    return
            if "busy" in mode():
                status, text = "503 Service Unavailable", "maintenance"
            conn.sendall(("HTTP/1.1 %s\r\nContent-Type: application/xml\r\nContent-Length: %d\r\n\r\n%s" % (status, len(text), text)).encode())
    except (OSError, ValueError, IndexError) as e:
        note("error %r" % e)
    finally:
        raw.close()

context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(CERT, KEY)
server = None
while True:
    if "down" in mode():
        if server:
            server.close()
            server = None
        time.sleep(0.2)
        continue
    if not server:
        server = socket.create_server((ADDRESS, 4443))
        server.settimeout(0.2)
        note("listening")
    try:
        threading.Thread(target=client, args=(server.accept()[0], context), daemon=True).start()
    except socket.timeout:
        pass
