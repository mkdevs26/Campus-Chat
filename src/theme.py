"""theme.py - colours, fonts and small widget helpers. This copies the WhatsApp Web LIGHT look.
Change a colour here and every window changes."""
import tkinter as tk

# ---------- WhatsApp Web colours ----------
BG = "#f0f2f5"          # app background, grey bars (header, input bar)
PANEL = "#ffffff"       # sidebar, cards, received bubbles
TEAL = "#008069"        # dark green (admin header)
ACCENT = "#00a884"      # WhatsApp green (buttons, links)
CHAT_BG = "#efeae2"     # beige conversation background
OUT = "#d9fdd3"         # MY bubbles (light green)
IN = "#ffffff"          # received bubbles
TEXT = "#111b21"
MUTED = "#667781"       # grey secondary text, clock, grey ticks
BORDER = "#e9edef"
SEL = "#f0f2f5"         # selected chat row
HOVER = "#f5f6f6"       # hovered chat row
BADGE = "#25d366"       # unread badge + online dot
TICK_BLUE = "#53bdeb"   # "read" ticks
DANGER = "#ea0038"
WARN = "#b7791f"
LINK = "#027eb5"
YELLOW = "#fff5c4"      # notice pill ("messages are encrypted")
INPUT = "#ffffff"

# ---------- fonts ----------
FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI", 10, "bold")
FONT_M = ("Segoe UI", 11)
FONT_S = ("Segoe UI", 8)
FONT_H = ("Segoe UI", 16, "bold")

# kind -> (background, text colour, hover colour)
_KINDS = {"primary": (ACCENT, "#ffffff", "#008f72"),
          "danger": (DANGER, "#ffffff", "#c40030"),
          "ghost": ("#e9edef", "#3b4a54", "#d9dde0"),
          "flat": (BG, "#54656f", "#d9dbdf")}          # flat = header buttons


def restyle(btn, kind):
    """Give a button one of the looks above (also used to switch looks later)."""
    bg, fg, hover = _KINDS[kind]
    btn._kind = kind
    btn.config(bg=bg, fg=fg, activebackground=hover, activeforeground=fg)


def button(parent, text, command, kind="primary", **kw):
    b = tk.Button(parent, text=text, command=command, relief="flat", bd=0, padx=14, pady=6,
                  font=FONT_B, cursor="hand2", disabledforeground="#aebac1", **kw)
    restyle(b, kind)
    return b


def enable(btn, on):
    """Enable/disable a themed button and grey it out when disabled."""
    if on:
        btn.config(state="normal")
        restyle(btn, btn._kind)
    else:
        btn.config(state="disabled", bg=BG if btn._kind == "flat" else BORDER)


def entry(parent, var=None, **kw):
    return tk.Entry(parent, textvariable=var, bg=INPUT, fg=TEXT, insertbackground=TEXT,
                    relief="flat", bd=0, highlightthickness=1, highlightbackground=BORDER,
                    highlightcolor=ACCENT, font=FONT_M, **kw)


def listbox(parent, **kw):
    return tk.Listbox(parent, bg=PANEL, fg=TEXT, selectbackground=ACCENT, selectforeground="#fff",
                      relief="flat", bd=0, highlightthickness=1, highlightbackground=BORDER,
                      font=FONT_M, activestyle="none", exportselection=False, **kw)


def card(parent, title):
    """A white titled panel. Returns (frame, title_label)."""
    frame = tk.Frame(parent, bg=PANEL, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER)
    lbl = tk.Label(frame, text=title, bg=PANEL, fg=MUTED, font=FONT_B, anchor="w")
    lbl.pack(fill="x", pady=(0, 6))
    return frame, lbl


AVATAR_COLORS = ["#25d366", "#53bdeb", "#ffa726", "#ef5350", "#ab47bc", "#26a69a", "#5c6bc0", "#8d6e63"]


def avatar_color(name):
    """The same name always gets the same colour."""
    return AVATAR_COLORS[sum(map(ord, name)) % len(AVATAR_COLORS)]


def draw_avatar(canvas, size, name, letter=None, online=None):
    """Round coloured avatar with a letter (and a green dot if the person is online)."""
    canvas.delete("all")
    canvas.create_oval(2, 2, size - 2, size - 2, fill=avatar_color(name), outline="")
    canvas.create_text(size / 2, size / 2, text=letter or name[:1].upper(), fill="#ffffff",
                       font=("Segoe UI", int(size * 0.34), "bold"))
    if online:
        r = size * 0.14
        canvas.create_oval(size - 2 - 2 * r, size - 2 - 2 * r, size - 2, size - 2,
                           fill=BADGE, outline=canvas["bg"], width=2)
