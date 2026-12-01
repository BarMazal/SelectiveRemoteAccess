"""
Remote Window Server
Runs on the host machine. Captures specific windows or a whole monitor
and routes injected input directly to target windows without disturbing focus.
"""

import asyncio
import websockets
import json
import base64
import io
import sys
import os
import subprocess
import glob
import shutil
from ctypes import windll, wintypes

try:
    import win32gui
    import win32con
    import win32api
    import win32ui
    import win32process
except ImportError:
    sys.exit("pywin32 not installed. Run: pip install pywin32")

try:
    from PIL import Image
except ImportError:
    sys.exit("Pillow not installed. Run: pip install Pillow")

try:
    import psutil
except ImportError:
    psutil = None

try:
    import mss
    HAS_MSS = True
except ImportError:
    HAS_MSS = False
    print("mss not installed — monitor capture disabled. Run: pip install mss")

PORT = 8765
JPEG_QUALITY = 70


# ---------------------------------------------------------------------------
# App launching — catalog and helpers
# ---------------------------------------------------------------------------

def _find_exe(*candidates):
    for path in candidates:
        if '*' in path:
            found = glob.glob(path)
            if found:
                return found[0]
        elif os.path.exists(path):
            return path
    return None


def _build_app_catalog():
    u = os.environ.get("USERNAME", "")
    entries = [
        ("chrome",      "Chrome",      _find_exe(
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        )),
        ("explorer",    "Explorer",    r"C:\Windows\explorer.exe"),
        ("powershell",  "PowerShell",  r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"),
        ("cmd",         "CMD",         r"C:\Windows\System32\cmd.exe"),
        ("notepad",     "Notepad",     r"C:\Windows\System32\notepad.exe"),
        ("paint",       "Paint",       r"C:\Windows\System32\mspaint.exe"),
        ("calc",        "Calculator",  r"C:\Windows\System32\calc.exe"),
        ("vscode",      "VSCode",      _find_exe(
            r"C:\Program Files\Microsoft VS Code\Code.exe",
            rf"C:\Users\{u}\AppData\Local\Programs\Microsoft VS Code\Code.exe",
        )),
        ("claude",      "Claude",      _find_exe(
            rf"C:\Users\{u}\AppData\Local\AnthropicClaude\Claude.exe",
            rf"C:\Users\{u}\AppData\Roaming\Claude\Claude.exe",
        )),
    ]
    catalog = {}
    for key, label, path in entries:
        if path and os.path.exists(path):
            catalog[key] = {"label": label, "path": path}

    wt = shutil.which("wt")
    if wt:
        catalog["wt"] = {"label": "Windows Terminal", "path": wt}

    return catalog


APPS = _build_app_catalog()

_SW_SHOWMINIMIZED = 2
_SW_RESTORE       = 9
_SWP_NOACTIVATE   = 0x0010
_SWP_NOZORDER     = 0x0004


def get_target_monitor_rect(session):
    """Return the best monitor rect for launching a new app on the right screen."""
    if session.mode == "monitor" and session.monitor_rect:
        return session.monitor_rect

    if session.mode == "window" and session.target_hwnd:
        try:
            import ctypes
            MONITOR_DEFAULTTONEAREST = 2
            hmon = ctypes.windll.user32.MonitorFromWindow(
                session.target_hwnd, MONITOR_DEFAULTTONEAREST
            )
            info = win32api.GetMonitorInfo(hmon)
            return list(info["Work"])
        except Exception:
            pass

    for m in list_monitors():
        if m["primary"]:
            return m["rect"]
    mons = list_monitors()
    return mons[0]["rect"] if mons else [0, 0, 1920, 1080]


async def launch_app_on_monitor(app_key, monitor_rect):
    """
    Launch an app on the given monitor without flashing on the wrong screen first.

    Chrome: uses --window-position flag so the first visible frame is already there.
    Others: SW_SHOWMINIMIZED launches straight to the taskbar (no visible frame on any
            screen), then we find the HWND, SetWindowPos to the target rect, and
            ShowWindow(SW_RESTORE) so the window's first visible frame is on the right
            monitor.
    """
    info = APPS.get(app_key)
    if not info:
        return False, f"'{app_key}' not available on this machine"

    exe = info["path"]
    x = int(monitor_rect[0])
    y = int(monitor_rect[1])
    r = int(monitor_rect[2])
    b = int(monitor_rect[3])
    w, h = r - x, b - y

    # Chrome supports --window-position, so the window goes straight to the right spot
    if app_key == "chrome":
        subprocess.Popen([exe, "--new-window",
                          f"--window-position={x},{y}",
                          f"--window-size={w},{h}"])
        return True, "Chrome launched"

    # Launch minimized to taskbar — never renders on any screen
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = _SW_SHOWMINIMIZED

    try:
        proc = subprocess.Popen([exe], startupinfo=si)
        pid  = proc.pid
    except Exception as exc:
        return False, str(exc)

    # Wait up to 5 s for the new window to appear
    hwnd = None
    for _ in range(50):
        await asyncio.sleep(0.1)

        def _cb(h, _):
            nonlocal hwnd
            if hwnd:
                return
            try:
                _tid, wpid = win32process.GetWindowThreadProcessId(h)
                if wpid == pid and win32gui.IsWindow(h) and win32gui.GetWindowText(h):
                    if win32gui.GetParent(h) == 0:   # top-level only
                        hwnd = h
            except Exception:
                pass

        win32gui.EnumWindows(_cb, None)
        if hwnd:
            break

    if not hwnd:
        return True, "Launched (window not found for repositioning)"

    # Move while still minimized → first visible frame is on the right monitor
    win32gui.SetWindowPos(hwnd, 0, x, y, w, h, _SWP_NOACTIVATE | _SWP_NOZORDER)
    win32gui.ShowWindow(hwnd, _SW_RESTORE)
    return True, f"Placed at ({x},{y}) {w}×{h}"


# ---------------------------------------------------------------------------
# Window discovery
# ---------------------------------------------------------------------------

def list_windows():
    results = []

    def callback(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if not title:
            return
        rect = win32gui.GetWindowRect(hwnd)
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        if w < 50 or h < 50:
            return

        process_name = "unknown"
        if psutil:
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                process_name = psutil.Process(pid).name()
            except Exception:
                pass

        results.append({
            "hwnd": hwnd,
            "title": title,
            "process": process_name,
            "rect": list(rect),
        })

    win32gui.EnumWindows(callback, None)
    return results


def list_monitors():
    monitors = []
    for hmon, _hdc, _rect in win32api.EnumDisplayMonitors(None, None):
        info = win32api.GetMonitorInfo(hmon)
        r = info["Monitor"]
        monitors.append({
            "rect": list(r),
            "primary": bool(info["Flags"] & 1),
            "width": r[2] - r[0],
            "height": r[3] - r[1],
        })
    return monitors


# ---------------------------------------------------------------------------
# Screen / window capture
# ---------------------------------------------------------------------------

def capture_window_client(hwnd):
    """
    Capture only the client area of a window using PrintWindow.
    Returns JPEG bytes, or None on failure.
    Client-area capture means (x,y) in the image == (x,y) for PostMessage.
    """
    try:
        cr = win32gui.GetClientRect(hwnd)          # (0, 0, cw, ch)
        cw, ch = cr[2], cr[3]
        if cw <= 0 or ch <= 0:
            return None, 0, 0

        hwnd_dc = win32gui.GetWindowDC(hwnd)
        mfc_dc  = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()

        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(mfc_dc, cw, ch)
        save_dc.SelectObject(bmp)

        # PW_CLIENTONLY = 1
        windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 1)

        info   = bmp.GetInfo()
        bmpstr = bmp.GetBitmapBits(True)

        win32gui.DeleteObject(bmp.GetHandle())
        save_dc.DeleteDC()
        mfc_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hwnd_dc)

        img = Image.frombuffer(
            "RGB", (info["bmWidth"], info["bmHeight"]),
            bmpstr, "raw", "BGRX", 0, 1
        )
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=JPEG_QUALITY)
        return buf.getvalue(), cw, ch

    except Exception as e:
        print(f"[capture_window] {e}")
        return None, 0, 0


def capture_monitor(rect):
    """Capture a whole monitor using mss. rect = [l, t, r, b]."""
    if not HAS_MSS:
        return None, 0, 0
    try:
        l, t, r, b = rect
        with mss.mss() as sct:
            mon = {"left": l, "top": t, "width": r - l, "height": b - t}
            shot = sct.grab(mon)
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=JPEG_QUALITY)
            return buf.getvalue(), r - l, b - t
    except Exception as e:
        print(f"[capture_monitor] {e}")
        return None, 0, 0


# ---------------------------------------------------------------------------
# Input injection  (window mode: PostMessage — no focus change)
# ---------------------------------------------------------------------------

def inject_mouse(hwnd, event, x, y, button=0):
    """
    x, y are client-area coordinates (top-left of client = 0,0).
    PostMessage does NOT change window focus or Z-order.
    """
    lparam = win32api.MAKELONG(x, y)

    if event == "move":
        win32api.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lparam)

    elif event == "down":
        wParam = win32con.MK_LBUTTON if button == 0 else win32con.MK_RBUTTON
        msg    = win32con.WM_LBUTTONDOWN if button == 0 else win32con.WM_RBUTTONDOWN
        win32api.PostMessage(hwnd, msg, wParam, lparam)

    elif event == "up":
        msg = win32con.WM_LBUTTONUP if button == 0 else win32con.WM_RBUTTONUP
        win32api.PostMessage(hwnd, msg, 0, lparam)

    elif event == "dblclick":
        wParam = win32con.MK_LBUTTON
        win32api.PostMessage(hwnd, win32con.WM_LBUTTONDBLCLK, wParam, lparam)

    elif event == "scroll":
        # button field is used as delta sign here: +1 up, -1 down
        delta = button * win32con.WHEEL_DELTA
        wparam = win32api.MAKELONG(0, delta & 0xFFFF)
        win32api.PostMessage(hwnd, win32con.WM_MOUSEWHEEL, wparam, lparam)


def inject_key(hwnd, vk, action):
    """
    Inject a keystroke to a specific window without changing focus.
    action: 'down' | 'up' | 'char'
    """
    scancode = win32api.MapVirtualKey(vk, 0)

    if action == "down":
        lparam = 1 | (scancode << 16)
        win32api.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, lparam)
    elif action == "up":
        lparam = 1 | (scancode << 16) | (1 << 30) | (1 << 31)
        win32api.PostMessage(hwnd, win32con.WM_KEYUP, vk, lparam)
    elif action == "char":
        win32api.PostMessage(hwnd, win32con.WM_CHAR, vk, 1)


# ---------------------------------------------------------------------------
# Monitor-mode input  (uses SendInput — moves real cursor to that monitor)
# ---------------------------------------------------------------------------

def inject_monitor_input(screen_x, screen_y, event, button=0):
    """
    For monitor mode: use SendInput at absolute screen coordinates.
    This moves the actual cursor, but since the remote user owns that monitor,
    it won't conflict with the local user on their own monitor.
    """
    import ctypes
    INPUT_MOUSE = 0
    MOUSEEVENTF_MOVE       = 0x0001
    MOUSEEVENTF_LEFTDOWN   = 0x0002
    MOUSEEVENTF_LEFTUP     = 0x0004
    MOUSEEVENTF_RIGHTDOWN  = 0x0008
    MOUSEEVENTF_RIGHTUP    = 0x0010
    MOUSEEVENTF_WHEEL      = 0x0800
    MOUSEEVENTF_ABSOLUTE   = 0x8000

    sm_cx = win32api.GetSystemMetrics(win32con.SM_CXSCREEN)
    sm_cy = win32api.GetSystemMetrics(win32con.SM_CYSCREEN)
    # Normalize to 0–65535
    abs_x = int(screen_x * 65535 / sm_cx)
    abs_y = int(screen_y * 65535 / sm_cy)

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                    ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                    ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class INPUT(ctypes.Structure):
        class _I(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT)]
        _anonymous_ = ("_i",)
        _fields_ = [("type", ctypes.c_ulong), ("_i", _I)]

    flags = MOUSEEVENTF_ABSOLUTE
    mouse_data = 0

    if event == "move":
        flags |= MOUSEEVENTF_MOVE
    elif event == "down":
        flags |= MOUSEEVENTF_MOVE | (MOUSEEVENTF_LEFTDOWN if button == 0 else MOUSEEVENTF_RIGHTDOWN)
    elif event == "up":
        flags |= MOUSEEVENTF_MOVE | (MOUSEEVENTF_LEFTUP if button == 0 else MOUSEEVENTF_RIGHTUP)
    elif event == "scroll":
        flags |= MOUSEEVENTF_WHEEL
        mouse_data = button * win32con.WHEEL_DELTA

    inp = INPUT(type=INPUT_MOUSE)
    inp.mi.dx = abs_x
    inp.mi.dy = abs_y
    inp.mi.mouseData = mouse_data & 0xFFFFFFFF
    inp.mi.dwFlags = flags
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def inject_keyboard_sendinput(vk, action):
    """
    Inject a keystroke via SendInput (monitor mode / reliable fallback).
    action: 'down' | 'up' | 'char'
    """
    import ctypes
    INPUT_KEYBOARD  = 1
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                    ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                    ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class INPUT(ctypes.Structure):
        class _I(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]
        _anonymous_ = ("_i",)
        _fields_ = [("type", ctypes.c_ulong), ("_i", _I)]

    if action == "char":
        # Send as Unicode so any character works regardless of keyboard layout
        for direction in (0, KEYEVENTF_KEYUP):
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.ki.wVk = 0
            inp.ki.wScan = vk  # Unicode code point
            inp.ki.dwFlags = KEYEVENTF_UNICODE | direction
            ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
    else:
        scancode = win32api.MapVirtualKey(vk, 0)
        flags = KEYEVENTF_KEYUP if action == "up" else 0
        inp = INPUT(type=INPUT_KEYBOARD)
        inp.ki.wVk = vk
        inp.ki.wScan = scancode
        inp.ki.dwFlags = flags
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


# ---------------------------------------------------------------------------
# WebSocket session handler
# ---------------------------------------------------------------------------

class Session:
    def __init__(self):
        self.mode = None           # 'window' | 'monitor'
        self.target_hwnd = None
        self.monitor_rect = None
        self.streaming = False
        self.fps = 10


async def handle_client(websocket):
    s = Session()
    stream_task = None
    addr = websocket.remote_address
    print(f"[+] connected {addr}")

    async def stream():
        while s.streaming:
            try:
                if s.mode == "window" and s.target_hwnd:
                    if not win32gui.IsWindow(s.target_hwnd):
                        await websocket.send(json.dumps({"type": "error", "msg": "Window closed"}))
                        break
                    data, w, h = capture_window_client(s.target_hwnd)
                elif s.mode == "monitor" and s.monitor_rect:
                    data, w, h = capture_monitor(s.monitor_rect)
                else:
                    await asyncio.sleep(0.1)
                    continue

                if data:
                    await websocket.send(json.dumps({
                        "type": "frame",
                        "data": base64.b64encode(data).decode(),
                        "width": w,
                        "height": h,
                    }))

                await asyncio.sleep(1.0 / max(1, s.fps))

            except websockets.exceptions.ConnectionClosed:
                break
            except Exception as e:
                print(f"[stream] {e}")
                await asyncio.sleep(0.5)

    try:
        async for raw in websocket:
            msg = json.loads(raw)
            t = msg.get("type")
            print(f"  [{addr}] -> {t}")

            try:
                if t == "list_windows":
                    wins = list_windows()
                    print(f"  [{addr}] <- windows ({len(wins)} items)")
                    await websocket.send(json.dumps({"type": "windows", "windows": wins}))

                elif t == "list_monitors":
                    mons = list_monitors()
                    print(f"  [{addr}] <- monitors ({len(mons)} items)")
                    await websocket.send(json.dumps({"type": "monitors", "monitors": mons}))

                elif t == "select_window":
                    s.target_hwnd = msg["hwnd"]
                    s.mode = "window"
                    s.streaming = True
                    if stream_task and not stream_task.done():
                        stream_task.cancel()
                    stream_task = asyncio.create_task(stream())
                    await websocket.send(json.dumps({"type": "selected", "mode": "window", "hwnd": s.target_hwnd}))

                elif t == "select_monitor":
                    s.monitor_rect = msg["rect"]
                    s.mode = "monitor"
                    s.streaming = True
                    if stream_task and not stream_task.done():
                        stream_task.cancel()
                    stream_task = asyncio.create_task(stream())
                    await websocket.send(json.dumps({"type": "selected", "mode": "monitor"}))

                elif t == "stop":
                    s.streaming = False
                    if stream_task:
                        stream_task.cancel()

                elif t == "set_fps":
                    s.fps = max(1, min(30, int(msg.get("fps", 10))))

                elif t == "mouse":
                    if s.mode == "window" and s.target_hwnd:
                        inject_mouse(s.target_hwnd, msg["event"], msg["x"], msg["y"], msg.get("button", 0))
                    elif s.mode == "monitor" and s.monitor_rect:
                        rx, ry = msg["x"], msg["y"]
                        sx = s.monitor_rect[0] + rx
                        sy = s.monitor_rect[1] + ry
                        inject_monitor_input(sx, sy, msg["event"], msg.get("button", 0))

                elif t == "key":
                    if s.mode == "monitor":
                        inject_keyboard_sendinput(msg["vk"], msg["action"])
                    elif s.mode == "window" and s.target_hwnd:
                        inject_key(s.target_hwnd, msg["vk"], msg["action"])

                elif t == "list_apps":
                    apps_list = [{"id": k, "label": v["label"]} for k, v in APPS.items()]
                    print(f"  [{addr}] <- app_list ({len(apps_list)} apps)")
                    await websocket.send(json.dumps({"type": "app_list", "apps": apps_list}))

                elif t == "launch_app":
                    app_key = msg.get("app", "")
                    rect = get_target_monitor_rect(s)
                    ok, result_msg = await launch_app_on_monitor(app_key, rect)
                    print(f"  [{addr}] <- launch_result {app_key}: {result_msg}")
                    await websocket.send(json.dumps({
                        "type": "launch_result",
                        "app": app_key,
                        "ok": ok,
                        "msg": result_msg,
                    }))

            except Exception as exc:
                print(f"  [{addr}] ERROR handling '{t}': {exc}")
                try:
                    await websocket.send(json.dumps({"type": "error", "msg": str(exc)}))
                except Exception:
                    pass

    except websockets.exceptions.ConnectionClosed:
        pass
    finally:
        s.streaming = False
        if stream_task:
            stream_task.cancel()
        print(f"[-] disconnected {addr}")


async def main():
    print(f"Remote Window Server listening on ws://0.0.0.0:{PORT}")
    print("Press Ctrl+C to stop.\n")
    async with websockets.serve(handle_client, "0.0.0.0", PORT):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
