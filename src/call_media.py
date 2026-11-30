"""call_media.py - LIVE audio/video for calls. Owner: Member 4 (media + calls).

Needs optional libraries (the app still runs without them, the call is then only simulated):
    pip install sounddevice        -> microphone + speakers (live voice)
    pip install opencv-python      -> webcam (live video)

How a live call works (all through the server):
  mic --(every 50 ms)--> send_media("audio", bytes) --> server --> partner's speaker
  webcam --(6 fps)-----> send_media("video", PNG)   --> server --> partner's call window
Each part runs in its own thread so the chat window never freezes.
"""
import queue
import threading
import time

from config import AUDIO_BLOCK, AUDIO_RATE, VIDEO_FPS, VIDEO_SIZE

try:
    import sounddevice as sd
    AUDIO_OK = True
except (ImportError, OSError):          # OSError = PortAudio missing
    sd, AUDIO_OK = None, False

try:
    import cv2
    VIDEO_OK = True
except ImportError:
    cv2, VIDEO_OK = None, False


class CallMedia:
    def __init__(self, send_media):
        self.send_media = send_media            # function(kind, data) given by the GUI
        self.running = False
        self.muted = False
        self.play_q = queue.Queue(maxsize=50)   # received audio waiting to be played

    def start(self, with_video):
        self.running = True
        if AUDIO_OK:
            threading.Thread(target=self._mic_loop, daemon=True).start()
            threading.Thread(target=self._speaker_loop, daemon=True).start()
        if with_video and VIDEO_OK:
            threading.Thread(target=self._camera_loop, daemon=True).start()

    def stop(self):
        self.running = False                    # every loop below checks this flag and exits

    def play_audio(self, data):
        """Called by the GUI when audio arrives from the partner."""
        try:
            self.play_q.put_nowait(data)
        except queue.Full:
            pass                                # speaker is behind: drop it, stay real-time

    def _mic_loop(self):
        try:
            with sd.RawInputStream(samplerate=AUDIO_RATE, channels=1, dtype="int16",
                                   blocksize=AUDIO_BLOCK) as mic:
                while self.running:
                    data, _overflow = mic.read(AUDIO_BLOCK)       # blocks ~50 ms
                    if not self.muted:
                        self.send_media("audio", bytes(data))
        except Exception as e:
            print("Microphone error:", e)

    def _speaker_loop(self):
        try:
            with sd.RawOutputStream(samplerate=AUDIO_RATE, channels=1, dtype="int16") as spk:
                while self.running:
                    try:
                        spk.write(self.play_q.get(timeout=0.2))
                    except queue.Empty:
                        continue
        except Exception as e:
            print("Speaker error:", e)

    def _camera_loop(self):
        cam = cv2.VideoCapture(0)
        try:
            while self.running:
                ok, frame = cam.read()
                if ok:
                    frame = cv2.resize(frame, VIDEO_SIZE)         # small = fast over Wi-Fi
                    ok, png = cv2.imencode(".png", frame)         # tkinter can show PNG without extras
                    if ok:
                        self.send_media("video", png.tobytes())
                time.sleep(1 / VIDEO_FPS)
        finally:
            cam.release()
