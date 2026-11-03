# NTUT VPN for macOS

[中文](README.md) | **English**

A script for connecting to the National Taipei University of Technology VPN (`vpn.ntut.edu.tw`, GlobalProtect) on macOS, using OpenConnect from Homebrew. For Windows, see [ntut-vpn-windows](https://github.com/Willy19928/ntut-vpn-windows).

> This is a personal tool. It is **not** official university software and is not affiliated with NTUT.

## Features

- **Automatic reconnect**: the university's official client is forcibly disconnected after about 4 hours. This script logs in again on its own when the connection drops, without asking for the password again.
- **One authorization**: the sudo ticket is renewed every 60 seconds while the script runs, so reconnecting hours later does not ask for your Mac password again.
- **Nothing saved**: you type the VPN password at every start; it is never written to a file or the log.
- **OpenConnect signature check**: `openconnect` is verified with `codesign` before use, and the script refuses to run it if the signature is invalid.
- **Cleans up only its own connection**: on exit it stops only the OpenConnect process it started, flushes the DNS cache and revokes the sudo ticket.

## Requirements

- macOS (Apple Silicon or Intel)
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

Check that it is installed and its signature is valid (the script runs the same check before connecting):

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
4. Press **Ctrl+C** in Terminal to disconnect; the script stops OpenConnect and restores the system state. Do not just close the Terminal window.

The script's messages are in Traditional Chinese.

## How reconnecting works

- OpenConnect runs in the background, and the script checks every 5 seconds that it is still alive.
- After a drop it waits 5 seconds and logs in again, longer after repeated failures (5 × failures seconds).
- A connection that stays up for 60 seconds resets the failure count; 3 failures in a row stop the script to avoid locking the account.
- To be able to log in again, the VPN password stays in a shell variable while the script runs. It is overwritten and cleared on exit and never written to disk.

## What it changes

- While connected, the vpnc-script installed by Homebrew sets routes and DNS as pushed by the university server, including:
  - adding the VPN interface's (`utun`) DNS to the system DNS configuration;
  - setting the DNS of the active network service (for example Wi-Fi) to the university's DNS with `networksetup -setdnsservers`. This setting **persists across restarts**.
- On a normal disconnect, vpnc-script removes the VPN interface's DNS and sets that network service's DNS back to empty (automatic). If you had set DNS servers manually, you need to set them again afterwards.
- On exit it flushes the DNS cache (`dscacheutil -flushcache`, reloading `mDNSResponder`) and runs `sudo -k`.
- All Terminal output is appended to `~/vpn.log` (mode 600). Above 1 MB the log is renamed to `~/vpn.log.old` and started fresh. It holds no password, but does contain the username and connection details.
- While running it keeps a PID file `~/.vpn_ntut_<PID>.pid` in your home folder and deletes it on exit.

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

### It stops after 3 failures in a row

The script tries at most 3 times in a row so the account does not get locked. A wrong username (line 7) or password also uses up those attempts, so check your credentials first, then check that your normal internet works, and run it again.

### No internet after an abnormal exit

Force-quitting Terminal, killing the script, a crash or a power loss can skip the disconnect cleanup. Check these in order:

**1. Make sure no OpenConnect is left running**

OpenConnect runs in the background and may keep running if the script was killed:

```bash
pgrep -l openconnect
```

If it prints anything, let it exit normally so it runs its own disconnect cleanup:

```bash
sudo kill -INT $(pgrep openconnect)
```

**2. Make sure the DNS was cleared**

This is the most important step. The university's DNS is written into the network service settings and survives a restart; without the VPN those servers are usually unreachable, so you get "connected but web pages do not load".

List the network services, then check the DNS of the one in use (usually `Wi-Fi`):

```bash
networksetup -listallnetworkservices
networksetup -getdnsservers Wi-Fi
```

- `There aren't any DNS Servers set on Wi-Fi.`: fine, DNS comes from the network automatically.
- The university's DNS addresses (the ones OpenConnect showed while connecting): the DNS was not cleared. Set it back to automatic:

  ```bash
  sudo networksetup -setdnsservers Wi-Fi Empty
  ```

  If you had your own DNS servers before, set those instead, for example `sudo networksetup -setdnsservers Wi-Fi 1.1.1.1 8.8.8.8`.

You can also check and remove them in System Settings → Network → Wi-Fi → Details → DNS.

Then check that no VPN interface is left in the system DNS configuration:

```bash
scutil --dns | grep -n utun
```

Without the VPN connected this should print nothing. If it does, run `vpn.command` once more and press Ctrl+C after it connects so vpnc-script removes it, or restart the Mac.

Finally flush the DNS cache:

```bash
sudo dscacheutil -flushcache
sudo killall -HUP mDNSResponder
```

**3. Check routes**

```bash
netstat -rn -f inet | grep utun
```

With no VPN connected and no other VPN software running, there should be no IPv4 routes through `utun`. Leftover routes are cleared by turning Wi-Fi off and on, or by restarting.

**4. Still not working**

Turn Wi-Fi off and on, or restart the Mac. A restart clears routes and the VPN interface but **not** the DNS written to the network service in step 2, so check step 2 regardless.

## License

[GNU General Public License v3.0](LICENSE)
