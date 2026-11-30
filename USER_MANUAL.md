# SelectiveRemoteAccess — User Manual

## What this is

A remote-access tool that lets you control **specific windows** (or a whole monitor) on
another PC **without fighting with the person sitting at that PC**. The local user keeps
their own mouse and keyboard focus; your clicks and keystrokes go directly into the
target window in the background.

---

## Why it is different from Google Remote Desktop / VNC / RDP

| Feature | Standard remote access | SelectiveRemoteAccess |
|---|---|---|
| Shares the whole screen | Yes | Optional (monitor mode) |
| Steals mouse/keyboard focus | Yes — you fight the local user | **No** — input goes direct to target window |
| Local user can keep working | No | **Yes** |
| Works per-window | No | **Yes** |
| Requires a display server | Yes | No |
| Needs admin / IT approval | Usually | No (runs as a normal user) |

---

## Two operating modes

### Mode A — Window mode (recommended for most cases)

You pick a specific application window. Your mouse and keyboard events are injected
directly into that window's message queue using the Windows `PostMessage` API.
The window does **not** need to be in front, visible, or focused. The local user is
completely unaware and undisturbed.

**Works with:** browsers, Office, text editors, terminals, file explorer, most
standard Windows apps (Win32, WPF, WinForms, Electron, Qt).

**Does NOT work with:** DirectX/OpenGL games, apps that use Raw Input or DirectInput
(they bypass the Windows message queue and only read from the focused window).

### Mode B — Monitor mode (most reliable, dual-screen split)

You pick one of the host's physical monitors. The host machine captures that monitor's
output and streams it to you. Your input uses `SendInput` at absolute screen coordinates
on that monitor, moving the real cursor — but since you each own a *different* screen,
there is no conflict at all.

**Works with:** everything, including games and raw-input apps.

**Requirement:** the host must have two or more monitors. The local user should not
touch the monitor you are assigned.

---

## Installation

### Requirements
- Windows 10 / 11 (host and, for the Python client, the remote machine too)
- Python 3.8 or later (download from https://python.org)
- The browser client (`client.html`) works on any OS in any modern browser — no Python needed

### Steps

1. Copy the project folder to both machines (or just the host, and open `client.html` on yours).
2. On the host, open PowerShell in the project folder and run:
   ```powershell
   .\install.ps1
   ```
   This installs all Python packages and creates `start-server.bat` / `start-client.bat`.

---

## Starting the server (host machine)

Double-click **`start-server.bat`**, or run:
```
python server.py
```

You should see:
```
Remote Window Server listening on ws://0.0.0.0:8765
```

The server listens on **port 8765**. If Windows Firewall prompts you, click **Allow**.

### Opening the firewall port manually (if needed)
```powershell
New-NetFirewallRule -DisplayName "SelectiveRemoteAccess" `
  -Direction Inbound -Protocol TCP -LocalPort 8765 -Action Allow
```

---

## Connecting — Python client

Double-click **`start-client.bat`**, or run:
```
python client.py
```

1. In the **Server** field enter `<host-ip>:8765` (e.g. `192.168.1.42:8765`).
2. Click **Connect**.
3. Click **Refresh list** — the left panel fills with windows and monitors.
4. **Double-click** any item to start viewing and controlling it.

---

## Connecting — Browser client

Open **`client.html`** in Chrome, Edge, or Firefox (no install needed).

The interface is identical to the Python client. Works from any OS.

> **Note:** if you open the file directly from disk (`file://`), the browser may block
> WebSocket connections to remote hosts. If that happens, serve the file locally:
> ```
> python -m http.server 8080
> ```
> then open `http://localhost:8080/client.html`.

---

## Using the client

### Window list panel (left)
- Shows all visible windows grouped with their process name and title.
- Shows all monitors at the top of the list.
- Use the filter box to search by name.
- **Double-click** an entry to start streaming it.

### View panel (right)
- Displays the live image of the target window or monitor.
- The image scales to fit the panel while preserving aspect ratio.

### Input
- **Mouse:** move, left-click, right-click, double-click, and scroll wheel all work
  inside the view panel. Coordinates are automatically mapped to the target's resolution.
- **Keyboard:** click anywhere in the view panel first (to give it focus), then type
  normally. Special keys (F-keys, arrows, Ctrl, Alt, Shift, Enter, etc.) are forwarded.

### FPS control
- Default is **10 FPS** (good for most work, low network load).
- Increase to 20–30 for smoother interaction (more bandwidth).
- Use the spinner in the top bar.

---

## Network setup (internet access)

The server has **no built-in authentication**. Use an SSH tunnel for secure remote access:

```bash
# On your machine — replace user and host-ip
ssh -L 8765:localhost:8765 user@host-ip
```

Then connect the client to `localhost:8765`. All traffic goes through the encrypted
SSH channel and the server port never needs to be exposed to the internet.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| "Connection refused" | Server not running, or firewall blocking port 8765 | Start `server.py`; check firewall |
| Window list is empty | No visible windows found | Click Refresh list again; check server console |
| Clicks have no effect | Target app uses Raw Input (game, DirectInput app) | Switch to Monitor mode |
| Image is black | App uses hardware acceleration that blocks `PrintWindow` | Switch to Monitor mode |
| Very laggy | High-res window over slow network | Lower the FPS; reduce window size on host |
| Korean / CJK text not typing | IME input not supported via `WM_CHAR` | Type in the host's own input method directly |

---

## Known limitations

- **Windows only** — `pywin32`, `PrintWindow`, and `PostMessage` are Windows APIs.
- Some apps (games, DirectX) ignore background `PostMessage` input → use Monitor mode.
- Drag-and-drop between applications is not supported.
- Clipboard is not synchronized (copy on host, paste on host).
- No audio forwarding.

---

## Project structure

```
SelectiveRemoteAccess/
├── server.py          Host-side: captures windows, injects input
├── client.py          Remote-side Python viewer (tkinter)
├── client.html        Remote-side browser viewer (no install)
├── install.ps1        One-step installer + launcher creator
├── requirements.txt   Python dependencies
├── USER_MANUAL.md     This file
└── README.md          Quick-start overview
```
