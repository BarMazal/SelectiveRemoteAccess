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
   This creates a `.venv` virtual environment, installs all Python packages into it,
   runs the pywin32 post-install step (which copies the required DLLs), and creates
   `start-server.bat` / `start-client.bat` that activate the venv automatically.

> **Note:** Always use `start-server.bat` / `start-client.bat` to launch — they handle
> the venv activation. If you want to run `python server.py` manually, activate the
> venv first:
> ```powershell
> .\.venv\Scripts\Activate.ps1
> python server.py
> ```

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

## Connecting over the internet (no static IP needed)

The host machine almost certainly has a **dynamic IP address** that changes.
The easiest solution is **Tailscale** — a free, encrypted VPN that gives each of
your devices a permanent private address (`100.x.x.x`) regardless of where they are
or what their real IP is.

### One-time setup (do this once on each machine)

1. Go to **tailscale.com**, create a free account, and download the client for
   Windows (or Android/iOS/macOS).
2. Install and sign in on **both** the host machine and your client machine (or phone).
3. Open **tailscale.com/admin** in a browser — you will see both devices listed with
   their `100.x.x.x` addresses. Note the host machine's address, e.g. `100.64.0.5`.

That is it. The two devices are now on a private encrypted network that only your
account can see. No port forwarding, no router settings, no static IP needed.

### Connecting

- In the client's **Server** field enter the host's Tailscale address: `100.64.0.5:8765`
- Everything else works exactly the same as on a local network.

**Security:** Tailscale uses WireGuard end-to-end encryption. Only devices logged into
your account can reach each other. No one on the internet can connect to your server —
there is no open port to attack.

---

## Network setup (SSH tunnel — alternative)

If you cannot install Tailscale, use an SSH tunnel instead:

```bash
# On your machine — replace user and host-ip
ssh -L 8765:localhost:8765 user@host-ip
```

Then connect the client to `localhost:8765`. All traffic goes through the encrypted
SSH channel. This requires the host to have SSH enabled and a known IP/hostname.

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

---

## End-to-end test walkthrough

This is the full sequence from zero to working remote access over the internet.

### Step 1 — Install Tailscale (both machines, one time)

1. On both the **host** (remote PC) and your **client** machine:
   - Download from **tailscale.com** and install.
   - Sign in with the same account.
2. Open **tailscale.com/admin**, find the host machine's address — something like `100.64.0.5`.
   Write it down.

### Step 2 — Set up the host machine

You can do this via any existing remote access (Google Remote Desktop, TeamViewer,
physically sitting at the PC — anything).

```powershell
# 1. Clone the project
git clone https://github.com/BarMazal/SelectiveRemoteAccess.git
cd SelectiveRemoteAccess

# 2. Install dependencies (creates .venv, installs packages, fixes pywin32)
.\install.ps1
```

Then:
- Arrange the windows you want to control on the **screen you are assigning** to remote
  access. If you have two monitors, move those windows to monitor 2.
- Start the server — no arguments needed:

```
python server.py
```

You should see:
```
Remote Window Server listening on ws://0.0.0.0:8765
```

If Windows Firewall asks, click **Allow** (or run the firewall command from the
"Starting the server" section above). The server keeps running in the background —
the local user can keep working normally.

### Step 3 — Connect from the client machine

**Option A — Python client:**
```
python client.py
```

**Option B — Browser client:**
Open `client.html` in Chrome or Edge (no install needed).

In either client:
1. In the **Server** field enter the host's Tailscale address: `100.64.0.5:8765`
2. Click **Connect** — status turns green.
3. Click **Refresh list** — the left panel fills with windows and monitors.
4. **Double-click** any item to start viewing and controlling it.

To launch a new app on the remote screen, click one of the buttons in the
**"Launch on remote screen"** panel at the bottom of the sidebar.

### Parameters summary

Neither the server nor the clients take command-line arguments — everything is
configured through the UI:

| Setting | Where | Default |
|---|---|---|
| Server address | Client UI — Server field | `localhost:8765` |
| FPS | Client UI — FPS slider | 10 |
| Target window / monitor | Client UI — double-click list item | none |
| Server port | Edit `PORT = 8765` in `server.py` | 8765 |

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
