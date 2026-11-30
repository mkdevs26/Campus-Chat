"""call_window.py - the pop-up window shown during a voice/video call (VIEW only).
It contains no network code: it just shows state and calls the functions it was given
(on_accept, on_decline, on_end, on_mute). client_gui.py owns the real call logic.
Dark call screen, like WhatsApp calls."""
import base64
import time
import tkinter as tk

import theme as T

CALL_BG, CALL_TEXT, CALL_MUTED = "#111b21", "#e9edef", "#8696a0"


class CallWindow(tk.Toplevel):
    def __init__(self, parent, peer, media, incoming, on_accept, on_decline, on_end, on_mute, note=""):
        super().__init__(parent)
        self.peer, self.media = peer, media
        self.on_accept, self.on_decline, self.on_end, self.on_mute = on_accept, on_decline, on_end, on_mute
        self.mode = "incoming" if incoming else "calling"     # incoming / calling / active
        self.started = None                                   # time the call was answered
        self.muted = False
        self._photo = None                                    # keep a reference or tkinter drops the image

        self.title(("Video" if media == "video" else "Voice") + " call")
        self.configure(bg=CALL_BG)
        self.resizable(False, False)

        cv = tk.Canvas(self, width=96, height=96, bg=CALL_BG, highlightthickness=0)
        T.draw_avatar(cv, 96, peer)
        cv.pack(pady=(22, 8), padx=60)
        tk.Label(self, text=peer, bg=CALL_BG, fg=CALL_TEXT, font=T.FONT_H).pack()
        self.status = tk.Label(self, text="", bg=CALL_BG, fg=CALL_MUTED, font=T.FONT_M)
        self.status.pack()
        self.timer = tk.Label(self, text="", bg=CALL_BG, fg=T.BADGE, font=T.FONT_B)
        self.timer.pack()
        self.video = None
        if media == "video":                                  # black box where the partner's video appears
            self.video = tk.Label(self, bg="#000", width=28, height=11, fg=CALL_MUTED, text="waiting for video...")
            self.video.pack(pady=8)
        if note:
            tk.Label(self, text=note, bg=CALL_BG, fg="#ffd279", font=T.FONT_S, wraplength=280).pack(pady=4)
        self.btns = tk.Frame(self, bg=CALL_BG)
        self.btns.pack(pady=16)
        self._show_buttons()
        self.protocol("WM_DELETE_WINDOW", self._close)        # the X button behaves like Hang up

    def _show_buttons(self):
        for w in self.btns.winfo_children():
            w.destroy()
        if self.mode == "incoming":
            T.button(self.btns, "Accept", self.on_accept).pack(side="left", padx=6)
            T.button(self.btns, "Decline", self.on_decline, "danger").pack(side="left", padx=6)
        elif self.mode == "calling":
            T.button(self.btns, "Cancel", self.on_end, "danger").pack()
        else:
            self.mute_btn = T.button(self.btns, "Mute", self._toggle_mute, "ghost")
            self.mute_btn.pack(side="left", padx=6)
            T.button(self.btns, "Hang up", self.on_end, "danger").pack(side="left", padx=6)

    def set_status(self, text):
        self.status.config(text=text)

    def connected(self):
        """The other person answered: start the timer and show Mute / Hang up."""
        self.mode, self.started = "active", time.time()
        self.set_status("Connected")
        self._show_buttons()
        self._tick()

    def _tick(self):
        if self.started and self.winfo_exists():
            self.timer.config(text=self.duration())
            self.after(1000, self._tick)                      # repeat every second

    def duration(self):
        s = int(time.time() - self.started) if self.started else 0
        return f"{s // 60:02d}:{s % 60:02d}"

    def _toggle_mute(self):
        self.muted = not self.muted
        self.mute_btn.config(text="Unmute" if self.muted else "Mute")
        self.on_mute(self.muted)

    def show_frame(self, png_bytes):
        """Show one video frame (a PNG) from the partner."""
        if self.video is not None:
            try:
                self._photo = tk.PhotoImage(data=base64.b64encode(png_bytes).decode())
                self.video.config(image=self._photo, width=self._photo.width(), height=self._photo.height())
            except tk.TclError:
                pass                                          # a damaged frame: skip it

    def _close(self):
        (self.on_decline if self.mode == "incoming" else self.on_end)()
