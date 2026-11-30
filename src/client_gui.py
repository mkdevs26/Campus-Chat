"""client_gui.py - the USER window (run one copy on each user laptop). WhatsApp Web look.
Owners: Member 2 (connection + text), Member 3 (rooms + private), Member 4 (files/voice/calls).

SCREENS
  1. Login screen : split layout - brand panel on the left, sign-in card on the right.
  2. Chat screen  : left = chat list (rooms + people), right = open conversation
                    (or a friendly empty state when no chat is selected).

IDEAS TO EXPLAIN
  * Every conversation has a KEY: ("room", "General") or ("user", "bob").
    self.views[key] is that conversation's own scrolling area, so history is kept per chat.
  * Messages from the server arrive in a queue; poll() reads it every 100 ms (GUI thread only).
  * A message "bubble" is a small rounded Canvas placed INSIDE a Text widget (window_create).
  * TICKS: every message I send gets a random id (mid). The server answers with "ack" messages:
        sent -> one grey tick | delivered -> two grey ticks | read -> two BLUE ticks
    and I redraw the tick label of that bubble (self.ticks[mid]).
  * When someone sends ME a message I answer with a "receipt": "delivered" right away, and
    "read" only if that chat is open AND this window has focus (otherwise when I open it).
"""
import mimetypes
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import tkinter as tk
import uuid
import wave
from tkinter import filedialog, messagebox, simpledialog

import theme as T

# ---------------------------------------------------------------- COLOR PALETTE (indigo theme)
# Applied on top of theme.py BEFORE any other module is imported, so every window
# (chat list, call window...) picks up the same colors. Edit the values to re-color the app.
PALETTE = {
    "ACCENT": "#5b5fc7",       # brand color: header band, badges, buttons
    "BG": "#ffffff",           # top bars, header strips
    "PANEL": "#f5f6fb",        # sidebar, cards, pills
    "CHAT_BG": "#eceef8",      # conversation background
    "BORDER": "#dcdff0",
    "TEXT": "#1f2233",
    "MUTED": "#6b7088",
    "OUT": "#d6d8ff",          # my bubbles
    "IN": "#ffffff",           # their bubbles
    "TICK_BLUE": "#2f80ed",
    "YELLOW": "#fff4cc",
    "DANGER": "#d93a4a",
    "WARN": "#d98a00",
    "LINK": "#4a4fd1",
}
for _name, _value in PALETTE.items():
    setattr(T, _name, _value)
from call_media import AUDIO_OK, VIDEO_OK, CallMedia, sd
from call_window import CallWindow
from chat_list import ChatList
from client_net import ChatClient
from config import (AUDIO_BLOCK, AUDIO_RATE, DEFAULT_ROOM, DOWNLOAD_DIR, MAX_FILE_MB,
                    PORT, SERVER_IP)
from protocol import ENCRYPTED

try:                                   # optional: lets us preview JPG/WebP images in chat
    from PIL import Image, ImageTk
    PIL_OK = True
except ImportError:
    PIL_OK = False

NAME_COLORS = ["#1f7aec", "#e55b13", "#c2185b", "#7b1fa2", "#00796b", "#6d4c41"]
TICKS = {"sent": ("✓", T.MUTED),               # server has it
         "delivered": ("✓✓", T.MUTED),         # receiver's app has it
         "read": ("✓✓", T.TICK_BLUE)}          # receiver opened the chat
RADIUS, PAD = 14, 10                           # bubble corner radius / inner padding
FILE_GLYPH = {"image": "▣", "video": "▶", "voice": "♪", "file": "▤"}   # little icon per file kind


# ---------------------------------------------------------------- small helper functions
def open_path(path):
    """Open a file with the computer's default program (image viewer, player...)."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError:
        messagebox.showinfo("File saved", f"Saved here:\n{path}")


def make_thumb(path):
    """Small preview picture for the chat, or None if the format is not supported."""
    try:
        if PIL_OK:
            img = Image.open(path)
            img.thumbnail((260, 260))
            return ImageTk.PhotoImage(img)
        img = tk.PhotoImage(file=path)                       # plain tkinter: PNG / GIF only
        step = max(1, -(-max(img.width(), img.height()) // 260))   # ceiling division
        return img.subsample(step)
    except Exception:
        return None


def size_text(n):
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


def rounded_rect(canvas, w, h, color, r=RADIUS):
    """Draw a rounded rectangle (a smoothed polygon) - the bubble background."""
    pts = [r, 0, w - r, 0, w, 0, w, r, w, h - r, w, h, w - r, h, r, h, 0, h, 0, h - r, 0, r, 0, 0]
    canvas.create_polygon(pts, smooth=True, fill=color, outline=color)


def separator(parent, **pack):
    """A thin horizontal divider line."""
    line = tk.Frame(parent, bg=T.BORDER, height=1)
    line.pack(fill="x", **pack)
    return line


class ChatApp:
    def __init__(self, root):
        self.root = root
        root.title("Campus Chat")
        root.geometry("1180x720")
        root.minsize(960, 600)
        root.configure(bg=T.BG)

        # ----- connection state -----
        self.net = None                  # ChatClient (network layer)
        self.username = ""
        self.room = DEFAULT_ROOM         # the room the SERVER says we are in
        self.ended = False               # True after reject/remove, so the message stays visible
        # ----- what the server told us -----
        self.users, self.rooms, self.offline = [], [], []
        # ----- conversations -----
        self.views = {}                  # key -> (holder frame, Text widget)
        self.current = None              # key of the conversation on screen
        self.unread = {}                 # key -> number of unread messages (green badge)
        self.unread_mids = {}            # key -> ids of received messages not yet reported as read
        self.last = {}                   # key -> (preview text, "HH:MM") for the chat list
        self.activity = {}               # key -> time of last message (to sort the list)
        self.dated = set()               # conversations that already show the "TODAY" pill
        self.ticks = {}                  # message id -> tick Label of MY bubble
        self.images = []                 # keep PhotoImage objects alive (tkinter forgets otherwise)
        # ----- voice message + call state -----
        self.recording, self.rec_frames, self.rec_thread = False, [], None
        self.call = None                 # dict while a call exists, else None

        self.build_login()
        self.build_main()
        self.show_login()
        root.bind("<FocusIn>", lambda e: self.flush_read())       # coming back = mark as read
        root.bind_all("<MouseWheel>", self._wheel)
        root.bind_all("<Button-4>", lambda e: self._wheel(e, -1))  # Linux wheel
        root.bind_all("<Button-5>", lambda e: self._wheel(e, 1))
        self.poll()

    def _wheel(self, e, direction=None):
        """Mouse wheel scrolls the chat list when the pointer is over it."""
        try:
            w = self.root.winfo_containing(e.x_root, e.y_root)
        except KeyError:
            return
        if w is not None and str(w).startswith(str(self.chat_list)):
            self.chat_list.scroll(direction if direction else (-1 if e.delta > 0 else 1))

    # ================================================================ LOGIN SCREEN
    def build_login(self):
        self.login = tk.Frame(self.root, bg=T.BG)

        # ----- left: brand panel -----
        brand = tk.Frame(self.login, bg=T.ACCENT, width=430)
        brand.pack(side="left", fill="y")
        brand.pack_propagate(False)
        logo = tk.Canvas(brand, width=64, height=64, bg=T.ACCENT, highlightthickness=0)
        logo.pack(anchor="w", padx=56, pady=(110, 0))
        logo.create_oval(2, 2, 62, 62, fill="#ffffff", outline="#ffffff")
        logo.create_text(32, 32, text="C", fill=T.ACCENT, font=("Segoe UI", 26, "bold"))
        tk.Label(brand, text="Campus Chat", bg=T.ACCENT, fg="#fff",
                 font=("Segoe UI", 26, "bold")).pack(anchor="w", padx=56, pady=(18, 4))
        tk.Label(brand, text="Talk to your class, your team\nand your friends - all on your own network.",
                 bg=T.ACCENT, fg="#fff", font=("Segoe UI", 11), justify="left").pack(anchor="w", padx=56)
        for line in ("Rooms and private chats", "Photos, files and voice messages",
                     "Voice and video calls"):
            tk.Label(brand, text="✓  " + line, bg=T.ACCENT, fg="#fff",
                     font=("Segoe UI", 10)).pack(anchor="w", padx=56, pady=(14, 0))

        # ----- right: sign-in card -----
        right = tk.Frame(self.login, bg=T.BG)
        right.pack(side="left", fill="both", expand=True)
        card = tk.Frame(right, bg=T.PANEL, padx=40, pady=34,
                        highlightthickness=1, highlightbackground=T.BORDER)
        card.place(relx=.5, rely=.5, anchor="center")
        tk.Label(card, text="Sign in", bg=T.PANEL, fg=T.TEXT,
                 font=("Segoe UI", 20, "bold")).pack(anchor="w")
        tk.Label(card, text="Request access - you can chat once the admin approves you.",
                 bg=T.PANEL, fg=T.MUTED, font=T.FONT, wraplength=320,
                 justify="left").pack(anchor="w", pady=(2, 20))
        self.ip_var = tk.StringVar(value=SERVER_IP)
        self.port_var = tk.StringVar(value=str(PORT))
        self.name_var = tk.StringVar()

        def field(parent, label, var):
            tk.Label(parent, text=label, bg=T.PANEL, fg=T.MUTED, font=T.FONT_S).pack(anchor="w")
            e = T.entry(parent, var, width=30)
            e.bind("<Return>", lambda _e: self.connect())
            return e

        row = tk.Frame(card, bg=T.PANEL)                    # server IP and port share one row
        row.pack(fill="x", pady=(0, 12))
        ip_box = tk.Frame(row, bg=T.PANEL)
        ip_box.pack(side="left", fill="x", expand=True)
        field(ip_box, "Server IP (Laptop 1)", self.ip_var).pack(fill="x", pady=(2, 0), ipady=7)
        port_box = tk.Frame(row, bg=T.PANEL)
        port_box.pack(side="left", padx=(10, 0))
        field(port_box, "Port", self.port_var).pack(fill="x", pady=(2, 0), ipady=7)
        port_box.winfo_children()[-1].config(width=8)

        field(card, "Your username", self.name_var).pack(fill="x", pady=(2, 16), ipady=7)
        self.connect_btn = T.button(card, "Request access", self.connect)
        self.connect_btn.pack(fill="x", ipady=6)
        self.login_msg = tk.Label(card, text="", bg=T.PANEL, fg=T.MUTED, font=T.FONT,
                                  wraplength=320, justify="left")
        self.login_msg.pack(anchor="w", pady=(12, 0))
        separator(card, pady=(14, 8))
        tk.Label(card, text=f"{'🔒' if ENCRYPTED else '🔓'}  Encryption: {'ON' if ENCRYPTED else 'OFF'}",
                 bg=T.PANEL, fg=T.MUTED, font=T.FONT_S).pack(anchor="w")

    def login_say(self, text, color=T.MUTED):
        self.login_msg.config(text=text, fg=color)

    def show_login(self):
        self.main.pack_forget()
        self.login.pack(fill="both", expand=True)

    def show_main(self):
        self.login.pack_forget()
        self.main.pack(fill="both", expand=True)

    def connect(self):
        name = self.name_var.get().strip()
        if not name:
            self.login_say("Please type a username", T.DANGER)
            return
        self.login_say("Connecting...")
        self.root.update_idletasks()
        try:
            net = ChatClient()
            net.connect(self.ip_var.get().strip(), int(self.port_var.get()), name)
        except (OSError, ValueError) as e:
            self.login_say(f"Could not connect: {e}", T.DANGER)
            return
        self.net, self.username, self.ended = net, name, False
        T.enable(self.connect_btn, False)

    # ================================================================ CHAT SCREEN LAYOUT
    def build_main(self):
        self.main = tk.Frame(self.root, bg=T.BG)

        # ----- left pane: my header, search, chat list -----
        side = tk.Frame(self.main, bg=T.PANEL, width=380)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)                         # keep the fixed width
        tk.Frame(self.main, bg=T.BORDER, width=1).pack(side="left", fill="y")
        me = tk.Frame(side, bg=T.BG, padx=16, pady=12)
        me.pack(fill="x")
        self.me_av = tk.Canvas(me, width=40, height=40, bg=T.BG, highlightthickness=0)
        self.me_av.pack(side="left")
        who = tk.Frame(me, bg=T.BG)
        who.pack(side="left", padx=12)
        self.me_lbl = tk.Label(who, bg=T.BG, fg=T.TEXT, font=("Segoe UI", 11, "bold"))
        self.me_lbl.pack(anchor="w")
        tk.Label(who, text="● online", bg=T.BG, fg=T.ACCENT, font=T.FONT_S).pack(anchor="w")
        T.button(me, "+ New room", self.new_room, "flat").pack(side="right")
        separator(side)
        sf = tk.Frame(side, bg=T.PANEL, padx=14, pady=10)
        sf.pack(fill="x")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh_sidebar())   # filter while typing
        tk.Label(sf, text="Search or start a new chat", bg=T.PANEL, fg=T.MUTED, font=T.FONT_S).pack(anchor="w")
        T.entry(sf, self.search_var).pack(fill="x", ipady=7, pady=(3, 0))
        separator(side)
        self.chat_list = ChatList(side, self.pick_chat)
        self.chat_list.pack(fill="both", expand=True)

        # ----- right pane: header, messages, input bar -----
        right = tk.Frame(self.main, bg=T.CHAT_BG)
        right.pack(side="left", fill="both", expand=True)
        head = tk.Frame(right, bg=T.BG, padx=16, pady=10)
        head.pack(fill="x")
        self.head_av = tk.Canvas(head, width=42, height=42, bg=T.BG, highlightthickness=0)
        self.head_av.pack(side="left")
        titles = tk.Frame(head, bg=T.BG)
        titles.pack(side="left", padx=12)
        self.title_lbl = tk.Label(titles, bg=T.BG, fg=T.TEXT, font=("Segoe UI", 12, "bold"), anchor="w")
        self.title_lbl.pack(anchor="w")
        self.sub_lbl = tk.Label(titles, bg=T.BG, fg=T.MUTED, font=T.FONT_S, anchor="w")
        self.sub_lbl.pack(anchor="w")
        self.vid_btn = T.button(head, "Video call", lambda: self.start_call("video"), "flat")
        self.vid_btn.pack(side="right", padx=(6, 0))
        self.voice_btn = T.button(head, "Voice call", lambda: self.start_call("voice"), "flat")
        self.voice_btn.pack(side="right")
        separator(right)

        # The input bar is packed at the BOTTOM first, so it always keeps its space;
        # the message area then takes whatever is left.
        bar = tk.Frame(right, bg=T.BG, padx=14, pady=12)
        bar.pack(side="bottom", fill="x")
        tk.Frame(right, bg=T.BORDER, height=1).pack(side="bottom", fill="x")
        self.msg_area = tk.Frame(right, bg=T.CHAT_BG)      # conversation views are packed in here
        self.msg_area.pack(fill="both", expand=True)

        pill = tk.Frame(bar, bg=T.PANEL, padx=6, pady=4,   # one rounded-looking "compose" box
                        highlightthickness=1, highlightbackground=T.BORDER)
        pill.pack(fill="x")
        self.attach_btn = T.button(pill, "+ Attach", self.pick_file, "flat")
        self.attach_btn.pack(side="left")
        self.rec_btn = T.button(pill, "Voice msg", self.toggle_record, "flat")
        self.rec_btn.pack(side="left", padx=4)
        self.msg_var = tk.StringVar()
        self.entry = T.entry(pill, self.msg_var)
        self.entry.pack(side="left", fill="x", expand=True, ipady=8, padx=8)
        self.entry.bind("<Return>", lambda _e: self.send_text())
        T.button(pill, "Send ➤", self.send_text).pack(side="left", padx=(4, 2), ipady=2)

        # empty state shown until a conversation is opened
        self.empty = tk.Frame(self.msg_area, bg=T.CHAT_BG)
        self.empty.pack(fill="both", expand=True)
        mid = tk.Frame(self.empty, bg=T.CHAT_BG)
        mid.place(relx=.5, rely=.45, anchor="center")
        badge = tk.Canvas(mid, width=84, height=84, bg=T.CHAT_BG, highlightthickness=0)
        badge.pack()
        badge.create_oval(2, 2, 82, 82, fill=T.PANEL, outline=T.BORDER)
        badge.create_text(42, 42, text="💬", font=("Segoe UI Emoji", 28))
        tk.Label(mid, text="Campus Chat", bg=T.CHAT_BG, fg=T.TEXT,
                 font=("Segoe UI", 18, "bold")).pack(pady=(14, 2))
        tk.Label(mid, text="Pick a room or a person on the left to start chatting.",
                 bg=T.CHAT_BG, fg=T.MUTED, font=T.FONT).pack()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ================================================================ CHAT LIST (left pane)
    def refresh_sidebar(self):
        """Build the list items (rooms + online people + offline people), sort them like
        WhatsApp (newest activity first) and hand them to the ChatList view."""
        if not hasattr(self, "chat_list"):
            return
        q = self.search_var.get().strip().lower()
        online = {u["name"] for u in self.users}
        counts = {}
        for u in self.users:
            counts[u["room"]] = counts.get(u["room"], 0) + 1
        items = []
        for r in set(self.rooms) | {self.room}:
            hint = f"{counts.get(r, 0)} online" + ("" if r == self.room else " · tap to join")
            items.append(self._item(("room", r), f"# {r}", hint, None, "#"))
        for name in sorted(online - {self.username}):
            items.append(self._item(("user", name), name, "online", True, name[0].upper()))
        for name in sorted(set(self.offline) - {self.username}):
            items.append(self._item(("user", name), name, "offline", False, name[0].upper()))
        items = [i for i in items if q in i["title"].lower()]
        items.sort(key=lambda i: (-self.activity.get(i["key"], 0), i["key"][0] != "room", i["title"].lower()))
        self.chat_list.set_items(items)

    def _item(self, key, title, default_preview, online, letter):
        preview, tm = self.last.get(key, (default_preview, ""))
        return {"key": key, "title": title, "preview": preview[:36] + ("…" if len(preview) > 36 else ""),
                "time": tm, "unread": self.unread.get(key, 0), "online": online,
                "letter": letter, "selected": key == self.current}

    def pick_chat(self, key):
        """A row of the chat list was clicked."""
        kind, name = key
        if kind == "room" and name != self.room:
            self.send({"type": "join_room", "room": name})   # screen switches when server says "joined"
        else:
            self.open_conv(key)

    def new_room(self):
        name = simpledialog.askstring("New room", "Room name:", parent=self.root)
        if name and name.strip():
            self.send({"type": "join_room", "room": name.strip()})   # server creates it if new

    def touch(self, key, preview, mine, sender=None):
        """Remember the last message of a chat (for the list) and re-sort."""
        prefix = "You: " if mine else (f"{sender}: " if sender else "")
        self.last[key] = (prefix + preview, time.strftime("%H:%M"))
        self.activity[key] = time.time()
        self.refresh_sidebar()

    # ================================================================ CONVERSATION VIEWS
    def view(self, key):
        """Get (or create) the Text widget that shows conversation `key`."""
        if key not in self.views:
            holder = tk.Frame(self.msg_area, bg=T.CHAT_BG)
            text = tk.Text(holder, height=1, width=1, bg=T.CHAT_BG, bd=0, highlightthickness=0,
                           wrap="word", state="disabled", cursor="arrow", padx=26, pady=14,
                           spacing1=4, spacing3=4)
            sb = tk.Scrollbar(holder, command=text.yview)
            text.config(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            text.pack(fill="both", expand=True)
            # tags decide the ALIGNMENT of each line (right = my messages, left = others)
            text.tag_config("right", justify="right")
            text.tag_config("left", justify="left")
            text.tag_config("center", justify="center")
            self.views[key] = (holder, text)
            if ENCRYPTED:                                    # yellow notice, like WhatsApp
                self._pill(key, "🔒 Messages in this app are encrypted on the network", T.YELLOW)
        return self.views[key][1]

    def open_conv(self, key):
        """Show conversation `key` on the right side."""
        self.empty.pack_forget()
        if self.current in self.views:
            self.views[self.current][0].pack_forget()
        self.view(key)
        self.views[key][0].pack(fill="both", expand=True)
        self.current = key
        self.unread[key] = 0
        self.update_header()
        self.flush_read(key)                                 # I am looking at it: send blue ticks
        self.refresh_sidebar()
        self.scroll_end(key)
        self.entry.focus_set()

    def update_header(self):
        if not self.current:
            return
        kind, name = self.current
        if kind == "room":
            members = [u["name"] for u in self.users if u["room"] == name]
            title, sub, letter, online = f"# {name}", ", ".join(members) or "nobody here", "#", None
            can_call = False                                # calls are one-to-one only
        else:
            online = any(u["name"] == name for u in self.users)
            title, sub, letter = name, "online" if online else "offline", name[0].upper()
            can_call = online and self.call is None
        self.title_lbl.config(text=title)
        self.sub_lbl.config(text=sub, fg=T.ACCENT if (kind == "user" and online) else T.MUTED)
        T.draw_avatar(self.head_av, 42, name, letter, online)
        T.enable(self.voice_btn, can_call)
        T.enable(self.vid_btn, can_call)

    def scroll_end(self, key):
        text = self.view(key)
        text.after_idle(lambda: text.yview_moveto(1))       # after_idle: wait until sizes are known

    # ---------- drawing messages ----------
    def _pill(self, key, text, bg=T.PANEL, fg=T.MUTED):
        """Small centred label (date, system notice, error)."""
        view = self.view(key)
        view.config(state="normal")
        lbl = tk.Label(view, text=text, bg=bg, fg=fg, font=T.FONT_S, padx=14, pady=5,
                       highlightthickness=1, highlightbackground=T.BORDER)
        start = view.index("end-1c")
        view.window_create("end-1c", window=lbl)
        view.insert("end-1c", "\n")
        view.tag_add("center", start, "end-1c")
        view.config(state="disabled")
        self.scroll_end(key)

    def _bubble(self, key, side, sender):
        """Create an empty bubble (Canvas + inner Frame) inside the conversation.
        side = "right" (me) or "left" (someone else). Returns the inner Frame to fill."""
        if key not in self.dated:                            # first message of the chat today
            self.dated.add(key)
            self._pill(key, "TODAY")
        text = self.view(key)
        text.config(state="normal")                         # Text must be editable to insert
        bg = T.OUT if side == "right" else T.IN
        canvas = tk.Canvas(text, bg=T.CHAT_BG, highlightthickness=0, bd=0)
        inner = tk.Frame(canvas, bg=bg)
        inner.canvas = canvas
        if side == "left" and sender:                        # sender name (groups only)
            color = NAME_COLORS[sum(map(ord, sender)) % len(NAME_COLORS)]
            tk.Label(inner, text=sender, bg=bg, fg=color, font=T.FONT_B).pack(anchor="w")
        start = text.index("end-1c")
        text.window_create("end-1c", window=canvas)          # put the bubble in the text
        text.insert("end-1c", "\n")
        text.tag_add(side, start, "end-1c")                  # the tag aligns this line left/right
        return inner

    def _finish(self, key, inner):
        """Size the canvas to its content, draw the rounded background, lock the text."""
        inner.update_idletasks()
        w, h = inner.winfo_reqwidth() + 2 * PAD, inner.winfo_reqheight() + PAD
        canvas = inner.canvas
        canvas.config(width=w, height=h)
        rounded_rect(canvas, w, h, inner["bg"])              # background first...
        canvas.create_window(PAD, PAD // 2, window=inner, anchor="nw")   # ...content on top
        self.view(key).config(state="disabled")
        self.scroll_end(key)

    @staticmethod
    def _footer(inner, mine):
        """Time (+ tick label for my messages). Returns the tick label or None."""
        row = tk.Frame(inner, bg=inner["bg"])
        row.pack(anchor="e", pady=(2, 0))
        tk.Label(row, text=time.strftime("%H:%M"), bg=inner["bg"], fg=T.MUTED, font=T.FONT_S).pack(side="left")
        tick = None
        if mine:
            tick = tk.Label(row, text="", width=3, bg=inner["bg"], fg=T.MUTED, font=T.FONT_S)
            tick.pack(side="left")                           # fixed width: bubble never resizes on update
        return tick

    def add_text(self, key, side, sender, body, mid=None):
        inner = self._bubble(key, side, sender)
        tk.Label(inner, text=body, bg=inner["bg"], fg=T.TEXT, font=T.FONT_M,
                 wraplength=420, justify="left").pack(anchor="w", pady=(2, 0))
        tick = self._footer(inner, side == "right")
        if tick and mid:
            self.ticks[mid] = tick                           # so an "ack" can change it later
        self._finish(key, inner)
        self.touch(key, body, side == "right", sender)

    def add_file(self, key, side, sender, kind, name, path, size, mid=None):
        inner = self._bubble(key, side, sender)
        bg = inner["bg"]
        if kind == "image":
            thumb = make_thumb(path)
            if thumb:
                self.images.append(thumb)
                pic = tk.Label(inner, image=thumb, bg=bg, cursor="hand2")
                pic.pack(pady=(2, 4))
                pic.bind("<Button-1>", lambda _e: open_path(path))   # click = open full size
        title = {"image": "Image", "video": "Video", "voice": "Voice message", "file": "File"}[kind]
        card = tk.Frame(inner, bg=bg)                        # [icon]  name / size / action
        card.pack(anchor="w", pady=(2, 0))
        tk.Label(card, text=FILE_GLYPH.get(kind, "▤"), bg=T.PANEL, fg=T.ACCENT,
                 font=("Segoe UI", 16), width=3, pady=6).pack(side="left", padx=(0, 10))
        info = tk.Frame(card, bg=bg)
        info.pack(side="left")
        tk.Label(info, text=name, bg=bg, fg=T.TEXT, font=T.FONT_B, wraplength=260,
                 justify="left").pack(anchor="w")
        tk.Label(info, text=f"{title} · {size_text(size)}", bg=bg, fg=T.MUTED,
                 font=T.FONT_S).pack(anchor="w")
        link = tk.Label(info, text="▶ Play" if kind == "voice" else "Open", bg=bg, fg=T.LINK,
                        font=("Segoe UI", 10, "underline"), cursor="hand2")
        link.pack(anchor="w")
        link.bind("<Button-1>", lambda _e: open_path(path))
        tick = self._footer(inner, side == "right")
        if tick and mid:
            self.ticks[mid] = tick
        self._finish(key, inner)
        self.touch(key, f"[{title}] {name}", side == "right", sender)

    def add_note(self, key, text, error=False):
        """Centred pill for system information (joined, left, errors, call ended)."""
        self._pill(key, text, "#fde8e8" if error else T.PANEL, T.DANGER if error else T.MUTED)

    def set_tick(self, mid, state):
        """The server told us how far my message got: redraw its ticks."""
        label = self.ticks.get(mid)
        if label and state in TICKS:
            text, color = TICKS[state]
            try:
                label.config(text=text, fg=color)
            except tk.TclError:                              # bubble was destroyed (back to login)
                self.ticks.pop(mid, None)

    # ================================================================ RECEIPTS (what I tell the sender)
    def is_seen(self, key):
        """True if I am really looking at conversation `key` (open + this window focused)."""
        return (key == self.current and self.main.winfo_ismapped()
                and self.root.focus_displayof() is not None)

    def send_receipt(self, state, mids):
        try:
            self.net.send({"type": "receipt", "state": state, "mids": mids})
        except (OSError, AttributeError):
            pass

    def on_incoming(self, key, mid):
        """A message for me arrived in conversation `key`."""
        seen = self.is_seen(key)
        if mid:
            if seen:
                self.send_receipt("read", [mid])             # delivered + read = blue ticks for sender
            else:
                self.send_receipt("delivered", [mid])        # two grey ticks for sender
                self.unread_mids.setdefault(key, []).append(mid)
        if not seen:
            self.unread[key] = self.unread.get(key, 0) + 1   # green badge in the list
        self.refresh_sidebar()

    def flush_read(self, key=None):
        """I opened a chat / came back to the window: report everything waiting as READ."""
        key = key or self.current
        if key and self.is_seen(key):
            mids = self.unread_mids.pop(key, [])
            if mids:
                self.send_receipt("read", mids)
            if self.unread.get(key):
                self.unread[key] = 0
                self.refresh_sidebar()

    # ================================================================ SENDING
    def send(self, header, payload=b""):
        """Send to the server; shows an error line in the open chat if the link is down."""
        try:
            self.net.send(header, payload)
            return True
        except (OSError, AttributeError):
            if self.current:
                self.add_note(self.current, "Send failed - not connected", True)
            return False

    def send_media(self, kind, data):
        """Used by the call THREADS (must not touch the GUI, so errors are ignored)."""
        try:
            self.net.send({"type": "call_media", "kind": kind}, data)
        except (OSError, AttributeError):
            pass

    def send_text(self):
        body = self.msg_var.get().strip()
        if not body or not self.current:
            return
        kind, name = self.current
        mid = uuid.uuid4().hex[:12]                          # unique id so the ticks can find this message
        header = ({"type": "group_msg", "text": body, "mid": mid} if kind == "room"
                  else {"type": "private", "to": name, "text": body, "mid": mid})
        if self.send(header):
            self.add_text(self.current, "right", None, body, mid)   # show it immediately
            self.msg_var.set("")

    def pick_file(self):
        path = filedialog.askopenfilename()
        if path:
            self.send_file(path)

    def send_file(self, path, kind=None):
        if not self.current:
            return
        size = os.path.getsize(path)
        if size > MAX_FILE_MB * 1024 * 1024:
            messagebox.showwarning("Too big", f"Maximum file size is {MAX_FILE_MB} MB")
            return
        if kind is None:                                    # guess image/video from the file type
            mime = mimetypes.guess_type(path)[0] or ""
            kind = "image" if mime.startswith("image") else "video" if mime.startswith("video") else "file"
        with open(path, "rb") as f:
            data = f.read()
        name, mid = os.path.basename(path), uuid.uuid4().hex[:12]
        ctype, target = self.current
        header = {"type": "file", "kind": kind, "filename": name, "mid": mid}
        if ctype == "user":
            header["to"] = target                           # private file
        if self.send(header, data):                         # data travels as the PAYLOAD (raw bytes)
            self.add_file(self.current, "right", None, kind, name, path, size, mid)

    # ---------- voice message (record from microphone) ----------
    def toggle_record(self):
        if not AUDIO_OK:                                    # no microphone library: pick an audio file
            path = filedialog.askopenfilename(filetypes=[("Audio", "*.wav *.mp3 *.ogg *.m4a")])
            if path:
                self.send_file(path, "voice")
            return
        if not self.recording:
            self.rec_frames, self.recording = [], True
            self.rec_btn.config(text="Stop & send")
            T.restyle(self.rec_btn, "danger")
            self.rec_thread = threading.Thread(target=self._record_loop, daemon=True)
            self.rec_thread.start()
        else:
            self.recording = False                          # tells the thread to stop
            self.rec_thread.join(timeout=1)
            self.rec_btn.config(text="Voice msg")
            T.restyle(self.rec_btn, "flat")
            if self.rec_frames:
                path = os.path.join(tempfile.gettempdir(), f"voice_{int(time.time())}.wav")
                with wave.open(path, "wb") as w:            # .wav = easy to play everywhere
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(AUDIO_RATE)
                    w.writeframes(b"".join(self.rec_frames))
                self.send_file(path, "voice")

    def _record_loop(self):
        try:
            with sd.RawInputStream(samplerate=AUDIO_RATE, channels=1, dtype="int16",
                                   blocksize=AUDIO_BLOCK) as mic:
                while self.recording:
                    data, _ = mic.read(AUDIO_BLOCK)
                    self.rec_frames.append(bytes(data))
        except Exception as e:
            print("Recording error:", e)
            self.recording = False

    # ================================================================ CALLS (voice / video)
    # Flow: caller sends "invite" -> callee window shows Accept/Decline -> "accept" ->
    #       both sides start CallMedia (mic/camera threads) -> either side "end"s.
    def start_call(self, media):
        if self.call or not self.current or self.current[0] != "user":
            return
        peer = self.current[1]
        if self.send({"type": "call", "to": peer, "action": "invite", "media": media}):
            self.open_call_window(peer, media, incoming=False)

    def open_call_window(self, peer, media, incoming):
        note = []
        if not AUDIO_OK:
            note.append("Simulated call: install 'sounddevice' for live audio.")
        if media == "video" and not VIDEO_OK:
            note.append("Install 'opencv-python' to send your camera.")
        win = CallWindow(self.root, peer, media, incoming, self.accept_call, self.decline_call,
                         self.end_call, self.set_mute, " ".join(note))
        win.set_status("Incoming call..." if incoming else "Calling...")
        self.call = {"peer": peer, "media": media, "win": win, "live": None}
        self.update_header()

    def accept_call(self):
        self.send({"type": "call", "to": self.call["peer"], "action": "accept"})
        self.call_connected()

    def decline_call(self):
        self.send({"type": "call", "to": self.call["peer"], "action": "decline"})
        self.finish_call("You declined the call")

    def end_call(self):
        if self.call:
            self.send({"type": "call", "to": self.call["peer"], "action": "end"})
            self.finish_call("Call ended")

    def set_mute(self, muted):
        if self.call and self.call["live"]:
            self.call["live"].muted = muted

    def call_connected(self):
        c = self.call
        c["win"].connected()
        c["live"] = CallMedia(self.send_media)             # starts mic / speaker / camera threads
        c["live"].start(c["media"] == "video")

    def finish_call(self, text):
        """Stop everything about the current call and clean up the window."""
        c, self.call = self.call, None
        if not c:
            return
        if c["live"]:
            c["live"].stop()
        duration = c["win"].duration() if c["win"].started else None
        if c["win"].winfo_exists():
            c["win"].destroy()
        self.add_note(("user", c["peer"]), text + (f" ({duration})" if duration else ""))
        self.update_header()

    def on_call(self, h):
        """A call message arrived from the server."""
        who, act = h.get("from"), h.get("action")
        if act == "invite":
            if self.call:                                   # already busy: auto-decline
                self.send({"type": "call", "to": who, "action": "decline"})
                return
            self.open_call_window(who, h.get("media", "voice"), incoming=True)
            self.root.bell()
        elif self.call and self.call["peer"] == who:
            if act == "accept":
                self.call_connected()
            elif act == "decline":
                self.finish_call(f"{who} declined the call")
            elif act == "end":
                self.finish_call("Call ended")

    # ================================================================ RECEIVING
    def poll(self):
        """Every 100 ms: take everything from the inbox queue and handle it."""
        net = self.net
        if net:
            while not net.inbox.empty():
                header, payload = net.inbox.get()
                try:
                    self.handle(header, payload)
                except Exception:
                    traceback.print_exc()                   # a bug in ONE message must not kill the app
        self.root.after(100, self.poll)

    def handle(self, h, payload):
        t = h.get("type")
        room_key = ("room", self.room)
        if t == "status":
            self.on_status(h)
        elif t == "users":
            self.users, self.rooms = h.get("users", []), h.get("rooms", [])
            self.offline = h.get("offline", [])
            self.refresh_sidebar()
            self.update_header()
        elif t == "ack":
            self.set_tick(h.get("mid"), h.get("state"))
        elif t == "group_msg":
            key = ("room", h.get("room"))
            self.add_text(key, "left", h.get("from"), h.get("text", ""))
            self.on_incoming(key, h.get("mid"))
        elif t == "private":
            key = ("user", h.get("from"))
            self.add_text(key, "left", None, h.get("text", ""))
            self.on_incoming(key, h.get("mid"))
        elif t == "system":
            self.add_note(room_key, h.get("text", ""))
        elif t == "error":
            self.add_note(self.current or room_key, h.get("text", ""), True)
            if h.get("call_failed") and self.call:           # e.g. "bob is busy"
                self.finish_call("Call failed")
        elif t == "joined":
            self.room = h.get("room", DEFAULT_ROOM)
            self.open_conv(("room", self.room))
        elif t == "file":
            self.on_file(h, payload)
        elif t == "call":
            self.on_call(h)
        elif t == "call_media" and self.call and self.call["live"]:
            if h.get("kind") == "audio":
                self.call["live"].play_audio(payload)
            elif self.call["win"].winfo_exists():
                self.call["win"].show_frame(payload)
        elif t in ("server_stop", "disconnected") and not self.ended:
            self.go_login("Server stopped" if t == "server_stop" else "Disconnected from server", T.WARN)

    def on_status(self, h):
        s = h.get("status")
        if s == "pending":
            self.login_say("Waiting for the admin to approve you...", T.WARN)
        elif s == "approved":
            self.room = h.get("room", DEFAULT_ROOM)
            self.me_lbl.config(text=self.username)
            T.draw_avatar(self.me_av, 40, self.username)
            self.show_main()
            self.open_conv(("room", self.room))
            self.add_note(self.current, "The admin approved you. Say hello!")
        else:                                               # rejected / revoked
            self.ended = True
            self.go_login(h.get("text") or s.capitalize(), T.DANGER)

    def on_file(self, h, payload):
        """Save the received bytes to disk, then show a bubble."""
        folder = os.path.join(DOWNLOAD_DIR, self.username)
        os.makedirs(folder, exist_ok=True)
        base, ext = os.path.splitext(h.get("filename", "file"))
        path, n = os.path.join(folder, base + ext), 1
        while os.path.exists(path):                         # never overwrite an older file
            path, n = os.path.join(folder, f"{base}_{n}{ext}"), n + 1
        with open(path, "wb") as f:
            f.write(payload)
        key = ("user", h["from"]) if h.get("private") else ("room", h.get("room"))
        sender = None if h.get("private") else h.get("from")
        self.add_file(key, "left", sender, h.get("kind", "file"), os.path.basename(path), path, len(payload))
        self.on_incoming(key, h.get("mid"))

    def go_login(self, message, color):
        """Back to the login screen (rejected, removed, server stopped...)."""
        self.ended = True                                   # ignore the 'disconnected' that follows
        if self.call:
            self.finish_call("Call ended")
        for holder, _ in self.views.values():
            holder.destroy()
        for d in (self.views, self.unread, self.unread_mids, self.last, self.activity, self.ticks):
            d.clear()
        self.dated.clear()
        self.current, self.users, self.rooms, self.offline = None, [], [], []
        self.empty.pack(fill="both", expand=True)           # next login starts from the empty state
        self.show_login()
        self.login_say(message, color)
        T.enable(self.connect_btn, True)

    def on_close(self):
        if self.call:
            self.end_call()
        if self.net:
            self.net.close()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    ChatApp(root)
    root.mainloop()