"""admin_gui.py - Laptop 1: the ADMIN window. It runs the server AND controls it.
Owner: Member 1 (Admin/Server).

Important tkinter rule: only the main thread may touch widgets. The server runs in
other threads, so it drops events into a Queue and poll() (main thread) reads them.
"""
import queue
import time
import tkinter as tk
from tkinter import messagebox

import theme as T

# ---------------------------------------------------------------- COLOR PALETTE (indigo theme)
# Same palette as client_gui.py, applied BEFORE other modules load so everything matches.
PALETTE = {
    "ACCENT": "#5b5fc7", "TEAL": "#3f43a3",          # TEAL = dark header bar
    "BG": "#ffffff", "PANEL": "#f5f6fb", "CHAT_BG": "#eceef8", "BORDER": "#dcdff0",
    "TEXT": "#1f2233", "MUTED": "#6b7088", "OUT": "#d6d8ff", "IN": "#ffffff",
    "TICK_BLUE": "#2f80ed", "YELLOW": "#fff4cc", "DANGER": "#d93a4a", "WARN": "#d98a00",
    "LINK": "#4a4fd1",
}
for _name, _value in PALETTE.items():
    setattr(T, _name, _value)

from config import BIND_HOST, PORT, local_ip
from protocol import ENCRYPTED
from server_core import ChatServer

CHIP_BG = "#5256b8"                                    # lighter indigo for the info chips


class AdminApp:
    def __init__(self, root):
        self.root = root
        root.title("Admin Console - Chat Server")
        root.geometry("980x700")
        root.minsize(820, 560)
        root.configure(bg=T.BG)
        self.q = queue.Queue()               # server threads -> GUI thread
        self.server = None
        self.last_pending = 0

        # ----- header bar -----
        head = tk.Frame(root, bg=T.TEAL, padx=20, pady=16)
        head.pack(fill="x")
        logo = tk.Canvas(head, width=46, height=46, bg=T.TEAL, highlightthickness=0)
        logo.pack(side="left")
        logo.create_oval(2, 2, 44, 44, fill="#ffffff", outline="#ffffff")
        logo.create_text(23, 23, text="A", fill=T.TEAL, font=("Segoe UI", 18, "bold"))
        titles = tk.Frame(head, bg=T.TEAL)
        titles.pack(side="left", padx=14)
        tk.Label(titles, text="Admin Console", bg=T.TEAL, fg="#ffffff",
                 font=("Segoe UI", 16, "bold")).pack(anchor="w")
        # this is the IP the 3 user laptops must type in their login box
        chips = tk.Frame(titles, bg=T.TEAL)
        chips.pack(anchor="w", pady=(6, 0))
        for text in (f"Give users this IP:  {local_ip()}", f"Port  {PORT}",
                     f"Encryption  {'ON' if ENCRYPTED else 'OFF'}"):
            tk.Label(chips, text=text, bg=CHIP_BG, fg="#ffffff", font=T.FONT_S,
                     padx=10, pady=3).pack(side="left", padx=(0, 6))
        self.btn = T.button(head, "Start server", self.toggle, "ghost")
        self.btn.pack(side="right", ipady=3)
        self.status = tk.Label(head, text="● Stopped", bg=T.TEAL, fg="#ffb3c1", font=T.FONT_B)
        self.status.pack(side="right", padx=16)

        # ----- two list cards -----
        mid = tk.Frame(root, bg=T.BG)
        mid.pack(fill="x", padx=16, pady=(16, 0))
        self.pending_lb, self.pending_title = self._list_card(
            mid, "PENDING REQUESTS", [("Approve", self.approve, "primary"), ("Reject", self.reject, "danger")])
        self.online_lb, self.online_title = self._list_card(
            mid, "ONLINE USERS", [("Remove access", self.revoke, "danger")])

        # ----- announcement bar -----
        ann, _ = T.card(root, "ANNOUNCEMENT")
        ann.pack(fill="x", padx=20, pady=12)
        bar = tk.Frame(ann, bg=T.PANEL)
        bar.pack(fill="x")
        self.note_var = tk.StringVar()
        e = T.entry(bar, self.note_var)
        e.pack(side="left", fill="x", expand=True, ipady=8)
        e.bind("<Return>", lambda _e: self.announce())
        T.button(bar, "Announce to all", self.announce, "ghost").pack(side="left", padx=(10, 0), ipady=2)

        # ----- event log -----
        log_card, _ = T.card(root, "SERVER EVENTS")
        log_card.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        holder = tk.Frame(log_card, bg=T.PANEL)
        holder.pack(fill="both", expand=True)
        sb = tk.Scrollbar(holder)
        sb.pack(side="right", fill="y")
        self.events = tk.Text(holder, bg=T.PANEL, fg=T.TEXT, relief="flat", bd=0, font=("Consolas", 10),
                              state="disabled", padx=10, pady=8, spacing1=2, spacing3=2,
                              yscrollcommand=sb.set)
        sb.config(command=self.events.yview)
        self.events.pack(side="left", fill="both", expand=True)
        for tag, color in (("good", T.ACCENT), ("bad", T.DANGER), ("warn", T.WARN)):
            self.events.tag_config(tag, foreground=color)
        self.events.tag_config("time", foreground=T.MUTED)

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.poll()

    def _list_card(self, parent, title, buttons):
        card, lbl = T.card(parent, title)
        card.pack(side="left", fill="both", expand=True, padx=4)
        lb = T.listbox(card, height=9)
        lb.pack(fill="both", expand=True)
        row = tk.Frame(card, bg=T.PANEL)
        row.pack(fill="x", pady=(10, 0))
        for text, cmd, kind in buttons:
            T.button(row, text, cmd, kind).pack(side="left", padx=(0, 8), ipady=2)
        return lb, lbl

    @staticmethod
    def selected(lb):
        sel = lb.curselection()
        return lb.get(sel[0]) if sel else None

    # ---- button actions (all of them just call the server object) ----
    def approve(self):
        if self.server and (n := self.selected(self.pending_lb)):
            self.server.approve(n)

    def reject(self):
        if self.server and (n := self.selected(self.pending_lb)):
            self.server.reject(n)

    def revoke(self):
        if self.server and (n := self.selected(self.online_lb)):
            self.server.revoke(n)

    def announce(self):
        text = self.note_var.get().strip()
        if self.server and text:
            self.server.announce_all(text)
            self.note_var.set("")

    def toggle(self):
        """Start/Stop button."""
        if self.server is None:
            try:
                # lambda = tiny function; it only queues the event (thread-safe)
                self.server = ChatServer(BIND_HOST, PORT,
                                         on_event=lambda t: self.q.put(("log", t)),
                                         on_change=lambda: self.q.put(("refresh", None)))
                self.server.start()
            except OSError as e:
                self.server = None
                messagebox.showerror("Cannot start server", f"{e}\n\nIs the port already in use?")
                return
            self.btn.config(text="Stop server")
            T.restyle(self.btn, "danger")
            self.status.config(text="● Running", fg="#b9ffd9")
        else:
            self.server.stop()
            self.server = None
            self.btn.config(text="Start server")
            T.restyle(self.btn, "ghost")
            self.status.config(text="● Stopped", fg="#ffb3c1")
            self.refresh()

    def log(self, text):
        tag = ("good" if "Approved" in text or "started" in text else
               "bad" if any(w in text for w in ("Rejected", "Revoked", "stopped", "disconnected")) else
               "warn" if "requested" in text else None)
        self.events.config(state="normal")
        self.events.insert("end", time.strftime("[%H:%M:%S]  "), "time")   # timestamp (display only)
        self.events.insert("end", text + "\n", tag)
        self.events.see("end")
        self.events.config(state="disabled")

    def refresh(self):
        """Redraw the two lists, but only if they really changed (keeps the selection)."""
        pend = self.server.pending() if self.server else []
        onl = self.server.online() if self.server else []
        for lb, items in ((self.pending_lb, pend), (self.online_lb, onl)):
            if list(lb.get(0, "end")) != items:
                lb.delete(0, "end")
                for i in items:
                    lb.insert("end", i)
        self.pending_title.config(text=f"PENDING REQUESTS ({len(pend)})")
        self.online_title.config(text=f"ONLINE USERS ({len(onl)})")
        if len(pend) > self.last_pending:
            self.root.bell()                                  # beep when a new request arrives
        self.last_pending = len(pend)

    def poll(self):
        """Runs every 200 ms in the GUI thread and empties the event queue."""
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "log":
                    self.log(data)
                else:
                    self.refresh()
        except queue.Empty:
            pass
        self.root.after(200, self.poll)

    def on_close(self):
        if self.server:
            self.server.stop()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    AdminApp(root)
    root.mainloop()