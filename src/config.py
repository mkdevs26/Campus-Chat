"""config.py - ONE place for every setting. Change values here, nowhere else.

Why a config file? All 4 laptops must agree on PORT, USE_ENCRYPTION and
SHARED_SECRET. Keeping them here means the whole team edits one file.
"""
import os
import socket
import sys

# ---------- network ----------
BIND_HOST = "0.0.0.0"     # server listens on every network card (Wi-Fi, LAN...)
PORT = 5555               # any free port above 1024; must be the same on all laptops
SERVER_IP = "127.0.0.1"   # default shown in the client. 127.0.0.1 = "this same laptop".
                          # On the real 4-laptop setup, type Laptop 1's IPv4 in the client box.

# ---------- chat ----------
DEFAULT_ROOM = "General"  # every approved user starts here
MAX_FILE_MB = 25          # biggest file/image/video we allow
# Received files are saved to <project root>/downloads/<username>/ (git-ignored).
DOWNLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "downloads")

# ---------- optional feature: encryption ----------
# True  -> every message is encrypted with the shared secret (needs: pip install cryptography)
# False -> plain messages (no extra install). ALL laptops must use the same value + secret.
USE_ENCRYPTION = True
# The secret is NOT meant to be committed. Set your own value with the environment variable
# CAMPUS_CHAT_SECRET (see README "Configuration"). It must be identical on EVERY laptop.
# If the variable is missing, the placeholder below is used so the app still runs for a quick local test.
_PLACEHOLDER_SECRET = "change-this-class-secret"
SHARED_SECRET = os.environ.get("CAMPUS_CHAT_SECRET", _PLACEHOLDER_SECRET)
if USE_ENCRYPTION and SHARED_SECRET == _PLACEHOLDER_SECRET:
    print("[config] WARNING: using the public placeholder secret. "
          "Set CAMPUS_CHAT_SECRET for real use.", file=sys.stderr)

# ---------- calls (live audio / video) ----------
AUDIO_RATE = 16000        # samples per second (16 kHz is fine for speech)
AUDIO_BLOCK = 800         # samples per packet = 50 ms of sound
VIDEO_SIZE = (200, 150)   # webcam frames are shrunk to this before sending
VIDEO_FPS = 6             # frames per second (kept low so Wi-Fi is not flooded)


def local_ip():
    """Best guess of this laptop's LAN IP (shown in the admin window).
    Trick: 'connect' a UDP socket to a fake address; nothing is sent, but the OS
    picks the network card it WOULD use, and we read that card's IP."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()
