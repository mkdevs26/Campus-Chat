"""chat_list.py - the left "chats" list, built like WhatsApp: avatar, name, last message,
time and a green unread badge on every row. Pure VIEW code: it only draws what it is given
and calls on_pick(key) when a row is clicked.

An "item" is a dict:  key, title, preview, time, unread, online, letter, selected
"""
import tkinter as tk

import theme as T


def _all_widgets(w):
    """w and every widget inside it (used to attach clicks / hover to the whole row)."""
    yield w
    for child in w.winfo_children():
        yield from _all_widgets(child)


class ChatList(tk.Frame):
    def __init__(self, parent, on_pick):
        super().__init__(parent, bg=T.PANEL)
        self.on_pick = on_pick
        # A Canvas + inner Frame is the standard way to get a scrollable list of widgets.
        self.canvas = tk.Canvas(self, bg=T.PANEL, highlightthickness=0, bd=0)
        sb = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=T.PANEL)
        self.win = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.config(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfig(self.win, width=e.width))

    def scroll(self, units):
        self.canvas.yview_scroll(units, "units")

    def set_items(self, items):
        """Redraw all rows (keeps the scroll position)."""
        top = self.canvas.yview()[0]
        for w in self.inner.winfo_children():
            w.destroy()
        for it in items:
            self._row(it)
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(top)

    def _row(self, it):
        bg = T.SEL if it["selected"] else T.PANEL
        row = tk.Frame(self.inner, bg=bg, cursor="hand2")
        row.pack(fill="x")

        av = tk.Canvas(row, width=48, height=48, bg=bg, highlightthickness=0)
        av.pack(side="left", padx=(14, 12), pady=9)
        T.draw_avatar(av, 48, it["title"].lstrip("# "), it["letter"], it["online"])

        right = tk.Frame(row, bg=bg)
        right.pack(side="right", padx=14)
        tk.Label(right, text=it["time"], bg=bg, font=T.FONT_S,
                 fg=T.BADGE if it["unread"] else T.MUTED).pack(anchor="e")
        if it["unread"]:                                    # green round badge with the number
            badge = tk.Canvas(right, width=22, height=22, bg=bg, highlightthickness=0)
            badge.create_oval(1, 1, 21, 21, fill=T.BADGE, outline="")
            badge.create_text(11, 11, text=str(min(it["unread"], 99)), fill="#fff", font=("Segoe UI", 8, "bold"))
            badge.pack(anchor="e", pady=(3, 0))

        mid = tk.Frame(row, bg=bg)
        mid.pack(side="left", fill="x", expand=True)
        tk.Label(mid, text=it["title"], bg=bg, fg=T.TEXT, font=("Segoe UI", 11), anchor="w").pack(fill="x")
        tk.Label(mid, text=it["preview"], bg=bg, fg=T.MUTED, font=T.FONT, anchor="w").pack(fill="x")

        tk.Frame(self.inner, bg=T.BORDER, height=1).pack(fill="x", padx=(74, 0))   # thin separator

        # one click handler + hover colour for every widget of the row
        widgets = list(_all_widgets(row))
        for w in widgets:
            w.bind("<Button-1>", lambda e, k=it["key"]: self.after_idle(self.on_pick, k))
            if not it["selected"]:
                w.bind("<Enter>", lambda e, ws=widgets: self._paint(ws, T.HOVER))
                w.bind("<Leave>", lambda e, ws=widgets: self._paint(ws, T.PANEL))

    @staticmethod
    def _paint(widgets, color):
        for w in widgets:
            try:
                w.config(bg=color)
            except tk.TclError:
                pass
