# NTUT VPN for macOS

[中文](README.md) | **English**

A script for connecting to the National Taipei University of Technology VPN (`vpn.ntut.edu.tw`, GlobalProtect) on macOS, using OpenConnect from Homebrew. For Windows, see [ntut-vpn-windows](https://github.com/Willy19928/ntut-vpn-windows).

> This is a personal tool. It is **not** official university software and is not affiliated with NTUT.

## Features

- **Automatic reconnect**: the university's official client is forcibly disconnected after about 4 hours. This script logs in again on its own when the connection drops, without asking for the password again.
- **One authorization**: you enter your Mac password once at the start; reconnecting or waking from sleep does not ask for it again.
- **Nothing saved**: you type the VPN password at every start; it is never written to a file or the log.
- **OpenConnect signature check**: `openconnect` is verified with `codesign` before use, and the script refuses to run it if the signature is invalid. Homebrew's Intel build is not signed, so the check is skipped for it.
- **Restores the network settings**: on exit it stops the OpenConnect it started and sets DNS back to what it was before.

## Requirements

- macOS (Apple Silicon or Intel; Homebrew has ended support for Intel and builds from source there, which takes long)
- [Homebrew](https://brew.sh/) and OpenConnect
- An account that can use `sudo`, i.e. a Mac administrator account (needed to set up the VPN)

## Installation

### 1. Install Homebrew

Skip this if you already have it. Open Terminal and paste the install command from the [Homebrew site](https://brew.sh/):

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

It asks for your Mac login password. On Apple Silicon, follow the installer's "Next steps" to add `brew` to your PATH, usually:

```bash
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
eval "$(/opt/homebrew/bin/brew shellenv)"
```

### 2. Install OpenConnect

```bash
brew install openconnect
```

Check that it is installed and its signature is valid (the script runs the same check before connecting; the Intel build is reported as not signed, which is normal):

```bash
openconnect --version
codesign -v "$(command -v openconnect)" && echo signature OK
```

The script looks for `openconnect` in `/opt/homebrew/bin` (Apple Silicon) and `/usr/local/bin` (Intel), so no extra path setup is needed.

### 3. Download the script and set your username

1. Download [`vpn.command`](vpn.command), for example into Downloads.
2. Open it in a text editor and put your VPN username on line 7:

   ```bash
   VPN_USER="your-id"
   ```

### 4. Make it executable

Files downloaded from the web are not executable, so double-clicking will fail. Run this once in Terminal:

```bash
chmod +x ~/Downloads/vpn.command
```

The first time you double-click it, macOS may say it cannot be opened because the developer cannot be verified. Right-click the file in Finder → Open → Open, or go to System Settings → Privacy & Security and click "Open Anyway" next to `vpn.command`. After that, double-clicking works.

To skip the permission step, you can also run it through bash without `chmod`:

```bash
bash ~/Downloads/vpn.command
```

## Usage

1. Double-click `vpn.command` (or run it in Terminal); a Terminal window opens.
2. Enter your **Mac login password** (for sudo) first, then your **VPN password**. The VPN password must be entered within 60 seconds and is not echoed.
3. Once "VPN 隧道已建立" (tunnel established) appears, campus resources are reachable.
4. Press **Ctrl+C** in Terminal to disconnect and wait for "VPN 服務已完全終止" (stopped). Closing the window also disconnects and restores the network settings.

The script's messages are in Traditional Chinese.

## How reconnecting works

- When the tunnel drops briefly, OpenConnect reconnects by itself first; if that takes more than 120 seconds, the script logs in again.
- When a stable connection (60 seconds or more) ends, it logs in again at once. If that fails, it waits 5, 10, 20, then 30 seconds between tries and stops after 5 failures in a row.
- While the university's server cannot be reached or does not answer properly (for example, no internet or server maintenance), it keeps trying for up to 60 minutes, apart from the 5 failures. The password has not been sent at that point.
- If the very first connection fails, the login is rejected or the certificate check fails, it stops at once and never sends the password repeatedly.
- It uses the HTTPS/TLS tunnel only (`--no-dtls`), because the ESP/UDP tunnel can drop for minutes when the server changes keys.
- To be able to log in again, the VPN password stays in memory while the script runs. It is never written to disk.

## What it changes

- While connected, the vpnc-script installed by Homebrew sets routes and DNS as pushed by the university server, including:
  - adding the VPN interface's (`utun`) DNS to the system DNS configuration;
  - setting the DNS of the active network service (for example Wi-Fi) to the university's DNS with `networksetup -setdnsservers`. This setting **persists across restarts**.
- On disconnect these are removed and DNS is set back to what it was, including DNS servers you had set yourself.
- While running it keeps its state in `/var/db/ntut-vpn` (readable by root only, no password) and deletes it on exit.
- All Terminal output is appended to `~/vpn.log` (mode 600). Above 1 MB the log is renamed to `~/vpn.old.log` and started fresh. It holds no password, login cookie or username, but does contain connection details.

## Troubleshooting

### "找不到 openconnect 執行檔" (openconnect not found)

OpenConnect is not installed, or not in `/opt/homebrew/bin` or `/usr/local/bin`. Follow steps 1 and 2 under Installation and check the path with `command -v openconnect`.

### "缺乏有效的 macOS 程式碼簽章" (no valid code signature)

The signature check on `openconnect` failed, so the script refuses to run it. Reinstall and try again:

```bash
brew reinstall openconnect
codesign -v "$(command -v openconnect)" && echo signature OK
```

### Double-clicking does nothing or is blocked

See Installation step 4: run `chmod +x`, use right-click → Open the first time, or run it with `bash vpn.command`.

### "第一次連線失敗" (first connection failed) or "登入被拒" (login rejected)

Check your username (line 7) and password, then check that your normal internet works, and run it again.

### No internet after a crash or power loss

The university's DNS is written into the network service settings and survives a restart, so you may be "connected but web pages do not load". Run `vpn.command` once more; it restores what the last run left behind first.

You can also set DNS back to automatic yourself (replace `Wi-Fi` with the network service you use):

```bash
sudo networksetup -setdnsservers Wi-Fi Empty
```

If you had your own DNS servers before, use them in place of `Empty`.

## License

[GNU General Public License v3.0](LICENSE)
