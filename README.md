# Remote Window Access

Control specific windows on a remote PC **without fighting for focus** with the local user.

## Two modes

| Mode | How it works | Best for |
|------|-------------|---------|
| **Window mode** | Injects input directly to a window via PostMessage. The window does NOT need to be in front. The local user keeps their own focus. | Controlling a single app while someone else works freely |
| **Monitor mode** | Captures and controls one entire monitor. Uses real cursor movement (SendInput) scoped to that monitor. | Dual-screen split: each user owns a screen |

## Install

```
pip install -r requirements.txt
```

> **Windows only** — pywin32 and the Win32 API calls are Windows-specific.

## Usage

### On the host machine (the PC you want to access)

```
python server.py
```

This listens on port 8765. Make sure that port is open in Windows Firewall
(or use an SSH tunnel — see below).

### On your remote machine

```
python client.py
```

1. Enter the host's IP (or hostname) in the **Server** field, e.g. `192.168.1.10:8765`
2. Click **Connect**
3. Click **Refresh list** — you'll see all windows and monitors
4. **Double-click** a window or monitor to start viewing and controlling it

## Important limitations

**Window mode (PostMessage injection) works for:**
- Most standard Win32 / WPF / WinForms applications
- Browsers, Office apps, text editors, terminals
- File Explorer

**Window mode does NOT work for:**
- DirectX / OpenGL games (they read raw input, ignore PostMessage)
- Applications that check if the window is foreground before accepting input
- Full-screen exclusive apps

**Monitor mode** works for all apps but moves the real cursor — the local user
should not use that monitor while you do.

## Security note

The server has no authentication. For use over the internet:
- Run the server on localhost only and use an SSH tunnel:
  ```
  # On your machine:
  ssh -L 8765:localhost:8765 user@host-ip
  ```
  Then connect to `localhost:8765` in the client.
- Or add a password check in `handle_client()` before processing any messages.

## Extending

- **Window filter / allowlist**: edit `list_windows()` in server.py to only expose specific processes
- **Higher FPS**: increase `JPEG_QUALITY` down or use WebP; consider a WebRTC data channel for < 100ms latency
- **Encryption**: wrap the WebSocket in `websockets.serve(..., ssl=ssl_ctx)`
