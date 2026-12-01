"""
Remote Window Client
Runs on the remote machine (or the same machine for testing).
Shows the target window/monitor and sends your mouse+keyboard to it.
"""

import tkinter as tk
from tkinter import ttk, messagebox
import asyncio
import websockets
import json
import base64
import io
import threading
import queue

try:
    from PIL import Image, ImageTk
except ImportError:
    import sys; sys.exit("Pillow not installed. Run: pip install Pillow")


# ---------------------------------------------------------------------------
# VK code table (Windows Virtual Key codes)
# ---------------------------------------------------------------------------

VK_MAP = {
    "Return": 0x0D, "BackSpace": 0x08, "Tab": 0x09, "Escape": 0x1B,
    "Delete": 0x2E, "Insert": 0x2D, "Home": 0x24, "End": 0x23,
    "Prior": 0x21, "Next": 0x22,
    "Left": 0x25, "Up": 0x26, "Right": 0x27, "Down": 0x28,
    "F1": 0x70,  "F2": 0x71,  "F3": 0x72,  "F4": 0x73,
    "F5": 0x74,  "F6": 0x75,  "F7": 0x76,  "F8": 0x77,
    "F9": 0x78,  "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    "Control_L": 0xA2, "Control_R": 0xA3,
    "Alt_L": 0xA4,     "Alt_R": 0xA5,
    "Shift_L": 0xA0,   "Shift_R": 0xA1,
    "Win_L": 0x5B,     "Win_R": 0x5C,
    "space": 0x20,
    "comma": 0xBC, "period": 0xBE, "minus": 0xBD, "equal": 0xBB,
    "semicolon": 0xBA, "slash": 0xBF, "backslash": 0xDC,
    "bracketleft": 0xDB, "bracketright": 0xDD, "grave": 0xC0,
    "apostrophe": 0xDE,
}


def keysym_to_vk(keysym):
    if keysym in VK_MAP:
        return VK_MAP[keysym]
    if len(keysym) == 1:
        return ord(keysym.upper())
    return None


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Remote Window Client")
        self.root.geometry("1280x820")

        self.ws = None
        self.loop = asyncio.new_event_loop()
        self._frame_queue: queue.Queue = queue.Queue(maxsize=3)

        # Coordinate mapping state
        self._img_x = 0       # canvas offset where image starts
        self._img_y = 0
        self._img_w = 1       # displayed image size in canvas pixels
        self._img_h = 1
        self._tgt_w = 1       # actual target size (for scaling)
        self._tgt_h = 1

        self._items = []      # list of window/monitor dicts from server
        self._photo = None    # keep reference to avoid GC

        self._build_ui()

        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.root.after(33, self._tick_frames)

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self):
        # ---- top bar ----
        top = tk.Frame(self.root, pady=4)
        top.pack(fill=tk.X, padx=6)

        tk.Label(top, text="Server:").pack(side=tk.LEFT)
        self._srv = tk.StringVar(value="localhost:8765")
        tk.Entry(top, textvariable=self._srv, width=22).pack(side=tk.LEFT, padx=4)

        self._btn_connect = tk.Button(top, text="Connect", command=self._do_connect, width=8)
        self._btn_connect.pack(side=tk.LEFT)

        tk.Button(top, text="Refresh list", command=self._refresh_list, width=11).pack(side=tk.LEFT, padx=4)

        tk.Label(top, text="FPS:").pack(side=tk.LEFT, padx=(10, 0))
        self._fps = tk.IntVar(value=10)
        fps_spin = tk.Spinbox(top, from_=1, to=30, textvariable=self._fps, width=4,
                               command=self._send_fps)
        fps_spin.pack(side=tk.LEFT)
        fps_spin.bind("<Return>", lambda _: self._send_fps())

        self._status = tk.StringVar(value="Disconnected")
        tk.Label(top, textvariable=self._status, fg="firebrick", anchor="e").pack(side=tk.RIGHT)

        # ---- list pane ----
        pane = tk.PanedWindow(self.root, orient=tk.HORIZONTAL, sashwidth=5)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        list_frame = tk.Frame(pane, width=320)
        pane.add(list_frame, minsize=220)

        tk.Label(list_frame, text="Windows & Monitors", font=("", 9, "bold")).pack(anchor="w")

        self._filter_var = tk.StringVar()
        self._filter_var.trace_add("write", self._apply_filter)
        tk.Entry(list_frame, textvariable=self._filter_var, width=30).pack(fill=tk.X)

        _lb_frame = tk.Frame(list_frame)
        _lb_frame.pack(fill=tk.BOTH, expand=True)

        lb_scroll = tk.Scrollbar(_lb_frame)
        self._lb = tk.Listbox(_lb_frame, yscrollcommand=lb_scroll.set, selectmode=tk.SINGLE)
        lb_scroll.config(command=self._lb.yview)
        lb_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self._lb.pack(fill=tk.BOTH, expand=True)
        self._lb.bind("<Double-Button-1>", self._select_item)

        # ---- launch section ----
        _launch_outer = tk.Frame(list_frame, pady=4)
        _launch_outer.pack(fill=tk.X)
        tk.Label(_launch_outer, text="▶ Launch on remote screen",
                 font=("", 8, "bold"), fg="#888").pack(anchor="w", padx=4)
        self._launch_frame = tk.Frame(_launch_outer)
        self._launch_frame.pack(fill=tk.X, padx=4)
        tk.Label(self._launch_frame, text="(connect to load)",
                 fg="#555", font=("", 8)).pack(anchor="w")
        self._launch_status = tk.StringVar(value="")
        self._launch_status_lbl = tk.Label(
            _launch_outer, textvariable=self._launch_status,
            fg="#888", font=("", 8), wraplength=270, anchor="w")
        self._launch_status_lbl.pack(fill=tk.X, padx=4)

        # ---- canvas pane ----
        canvas_frame = tk.Frame(pane)
        pane.add(canvas_frame, minsize=400)

        self._info = tk.StringVar(value="Double-click an item on the left to start viewing")
        tk.Label(canvas_frame, textvariable=self._info, fg="gray", anchor="w").pack(fill=tk.X)

        self._canvas = tk.Canvas(canvas_frame, bg="#111", cursor="crosshair",
                                  highlightthickness=0)
        self._canvas.pack(fill=tk.BOTH, expand=True)

        self._canvas.bind("<Motion>",          self._on_move)
        self._canvas.bind("<ButtonPress-1>",   lambda e: self._on_btn(e, "down", 0))
        self._canvas.bind("<ButtonRelease-1>", lambda e: self._on_btn(e, "up",   0))
        self._canvas.bind("<ButtonPress-3>",   lambda e: self._on_btn(e, "down", 2))
        self._canvas.bind("<ButtonRelease-3>", lambda e: self._on_btn(e, "up",   2))
        self._canvas.bind("<Double-Button-1>", lambda e: self._on_btn(e, "dblclick", 0))
        self._canvas.bind("<MouseWheel>",      self._on_scroll)
        self._canvas.bind("<ButtonPress-1>",   self._grab_focus, add="+")
        self._canvas.bind("<KeyPress>",        self._on_keydown)
        self._canvas.bind("<KeyRelease>",      self._on_keyup)

        pane.paneconfigure(list_frame,   width=300)
        pane.paneconfigure(canvas_frame, width=960)

    # ------------------------------------------------------------------
    # Networking helpers
    # ------------------------------------------------------------------

    def _send(self, obj):
        if self.ws is None:
            return
        asyncio.run_coroutine_threadsafe(self.ws.send(json.dumps(obj)), self.loop)

    def _send_fps(self):
        self._send({"type": "set_fps", "fps": self._fps.get()})

    def _do_connect(self):
        addr = self._srv.get().strip()
        if not addr.startswith("ws"):
            addr = "ws://" + addr

        async def _connect():
            try:
                self._status.set("Connecting…")
                self.ws = await websockets.connect(addr)
                self._status.set("Connected ✓")
                self._btn_connect.config(text="Disconnect", command=self._do_disconnect)
                self._refresh_list()
                await self._ws_recv_loop()
            except Exception as exc:
                self._status.set(f"Error: {exc}")
                self.ws = None

        asyncio.run_coroutine_threadsafe(_connect(), self.loop)

    def _do_disconnect(self):
        async def _disc():
            if self.ws:
                await self.ws.close()
                self.ws = None
        asyncio.run_coroutine_threadsafe(_disc(), self.loop)
        self._status.set("Disconnected")
        self._btn_connect.config(text="Connect", command=self._do_connect)

    async def _ws_recv_loop(self):
        try:
            async for raw in self.ws:
                self._handle_msg(json.loads(raw))
        except websockets.exceptions.ConnectionClosed:
            self._status.set("Disconnected")
            self.ws = None
            self.root.after(0, lambda: self._btn_connect.config(text="Connect", command=self._do_connect))

    def _handle_msg(self, msg):
        t = msg.get("type")

        if t == "windows":
            wins = msg["windows"]
            # Keep monitors at top if already listed
            monitors = [i for i in self._items if i.get("_kind") == "monitor"]
            self._items = monitors + [dict(w, _kind="window") for w in wins]
            self.root.after(0, self._repopulate_list)

        elif t == "monitors":
            mons = msg["monitors"]
            windows = [i for i in self._items if i.get("_kind") == "window"]
            self._items = [dict(m, _kind="monitor") for m in mons] + windows
            self.root.after(0, self._repopulate_list)

        elif t == "frame":
            data = base64.b64decode(msg["data"])
            img  = Image.open(io.BytesIO(data))
            w, h = msg["width"], msg["height"]
            try:
                self._frame_queue.put_nowait((img, w, h))
            except queue.Full:
                pass

        elif t == "error":
            messagebox.showerror("Server error", msg.get("msg", "unknown"))

        elif t == "selected":
            mode = msg.get("mode", "")
            hwnd = msg.get("hwnd", "")
            label = f"Viewing: {mode} {'hwnd=' + str(hwnd) if hwnd else ''}"
            self.root.after(0, lambda: self._info.set(label))

        elif t == "app_list":
            apps = msg["apps"]
            self.root.after(0, lambda a=apps: self._update_launch_buttons(a))

        elif t == "launch_result":
            ok     = msg.get("ok", False)
            app    = msg.get("app", "")
            text   = msg.get("msg", "")
            prefix = "✓" if ok else "✗"
            color  = "#4a4" if ok else "#a44"
            self.root.after(0, lambda p=prefix, a=app, t2=text, c=color: [
                self._launch_status.set(f"{p} {a}: {t2}"),
                self._launch_status_lbl.config(fg=c),
            ])

    # ------------------------------------------------------------------
    # List helpers
    # ------------------------------------------------------------------

    def _refresh_list(self):
        self._send({"type": "list_monitors"})
        self._send({"type": "list_windows"})
        self._send({"type": "list_apps"})

    def _repopulate_list(self):
        self._apply_filter()

    def _apply_filter(self, *_):
        q = self._filter_var.get().lower()
        self._lb.delete(0, tk.END)
        for item in self._items:
            if item["_kind"] == "monitor":
                r = item["rect"]
                label = f"[MON] {'Primary' if item.get('primary') else 'Secondary'} {r[2]-r[0]}x{r[3]-r[1]}"
            else:
                label = f"[WIN] {item['process']} — {item['title'][:60]}"
            if not q or q in label.lower():
                self._lb.insert(tk.END, label)

    def _select_item(self, _event=None):
        sel = self._lb.curselection()
        if not sel:
            return
        # Find matching item (accounting for filter)
        q = self._filter_var.get().lower()
        visible = [i for i in self._items
                   if not q or q in (f"{i['_kind']} {i.get('process','')} {i.get('title','')} {i.get('rect','')}").lower()]
        idx = sel[0]
        if idx >= len(visible):
            return
        item = visible[idx]

        if item["_kind"] == "monitor":
            self._send({"type": "select_monitor", "rect": item["rect"]})
        else:
            self._send({"type": "select_window", "hwnd": item["hwnd"]})

    # ------------------------------------------------------------------
    # Launch helpers
    # ------------------------------------------------------------------

    def _update_launch_buttons(self, apps):
        for widget in self._launch_frame.winfo_children():
            widget.destroy()
        if not apps:
            tk.Label(self._launch_frame, text="(no apps available)",
                     fg="#555", font=("", 8)).pack(anchor="w")
            return
        row = None
        for i, app in enumerate(apps):
            if i % 4 == 0:
                row = tk.Frame(self._launch_frame)
                row.pack(fill=tk.X)
            tk.Button(row, text=app["label"], font=("", 8), padx=3, pady=1,
                      command=lambda k=app["id"]: self._launch_app(k)
                      ).pack(side=tk.LEFT, padx=1, pady=1)

    def _launch_app(self, app_key):
        self._send({"type": "launch_app", "app": app_key})
        self._launch_status.set(f"⏳ {app_key}…")
        self._launch_status_lbl.config(fg="#888")

    # ------------------------------------------------------------------
    # Frame rendering
    # ------------------------------------------------------------------

    def _tick_frames(self):
        try:
            img, tgt_w, tgt_h = self._frame_queue.get_nowait()
            cw = self._canvas.winfo_width()
            ch = self._canvas.winfo_height()
            if cw < 2 or ch < 2:
                self.root.after(33, self._tick_frames)
                return

            # Fit image into canvas preserving aspect ratio
            scale = min(cw / tgt_w, ch / tgt_h)
            dw = int(tgt_w * scale)
            dh = int(tgt_h * scale)
            resized = img.resize((dw, dh), Image.LANCZOS)

            self._photo = ImageTk.PhotoImage(resized)
            ox = (cw - dw) // 2
            oy = (ch - dh) // 2
            self._canvas.delete("all")
            self._canvas.create_image(ox, oy, image=self._photo, anchor="nw")

            # Store for coordinate mapping
            self._img_x = ox
            self._img_y = oy
            self._img_w = dw
            self._img_h = dh
            self._tgt_w = tgt_w
            self._tgt_h = tgt_h

        except queue.Empty:
            pass
        self.root.after(33, self._tick_frames)

    # ------------------------------------------------------------------
    # Coordinate mapping
    # ------------------------------------------------------------------

    def _canvas_to_target(self, cx, cy):
        rx = cx - self._img_x
        ry = cy - self._img_y
        if self._img_w <= 0 or self._img_h <= 0:
            return 0, 0
        x = int(rx * self._tgt_w / self._img_w)
        y = int(ry * self._tgt_h / self._img_h)
        return max(0, min(x, self._tgt_w - 1)), max(0, min(y, self._tgt_h - 1))

    # ------------------------------------------------------------------
    # Input handlers
    # ------------------------------------------------------------------

    def _grab_focus(self, _e):
        self._canvas.focus_set()

    def _on_move(self, e):
        x, y = self._canvas_to_target(e.x, e.y)
        self._send({"type": "mouse", "event": "move", "x": x, "y": y})

    def _on_btn(self, e, action, button):
        x, y = self._canvas_to_target(e.x, e.y)
        self._send({"type": "mouse", "event": action, "x": x, "y": y, "button": button})

    def _on_scroll(self, e):
        x, y = self._canvas_to_target(e.x, e.y)
        delta = 1 if e.delta > 0 else -1
        self._send({"type": "mouse", "event": "scroll", "x": x, "y": y, "button": delta})

    def _on_keydown(self, e):
        vk = keysym_to_vk(e.keysym)
        if vk:
            self._send({"type": "key", "vk": vk, "action": "down"})
        # Send WM_CHAR for printable characters
        if e.char and len(e.char) == 1 and e.char.isprintable():
            self._send({"type": "key", "vk": ord(e.char), "action": "char"})

    def _on_keyup(self, e):
        vk = keysym_to_vk(e.keysym)
        if vk:
            self._send({"type": "key", "vk": vk, "action": "up"})


# ---------------------------------------------------------------------------

def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
