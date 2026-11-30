"""protocol.py - the "language" the server and clients speak.

TCP is a stream of bytes with no message boundaries, so we add our own framing.
Every message on the wire looks like this:

    [ 4 bytes: header size ][ 4 bytes: payload size ][ header (JSON) ][ payload (raw bytes) ]

* header  = small JSON dict that says WHAT this message is, e.g. {"type": "group_msg", "text": "hi"}
* payload = big binary data (file bytes, audio chunk, video frame). Empty for normal text.

Because the receiver always reads an EXACT number of bytes, a 20 MB video can never
arrive "half finished" (a classic socket bug mentioned in the help guide).

Optional feature - ENCRYPTION: if enabled, header and payload are encrypted with Fernet
(AES-128 + integrity check) using a key made from SHARED_SECRET. Anyone sniffing the
Wi-Fi only sees random bytes.
"""
import base64
import hashlib
import json
import struct

from config import MAX_FILE_MB, SHARED_SECRET, USE_ENCRYPTION

try:
    from cryptography.fernet import Fernet, InvalidToken
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False
    InvalidToken = ValueError     # placeholder so the except line below still works

if USE_ENCRYPTION and not HAS_CRYPTO:
    # Fail loudly: a laptop silently running WITHOUT encryption could never talk to the others.
    raise SystemExit("USE_ENCRYPTION is True but 'cryptography' is missing.\n"
                     "Run:  pip install cryptography   (or set USE_ENCRYPTION = False in config.py)")

ENCRYPTED = USE_ENCRYPTION
# Fernet needs a 32-byte url-safe key; we get one by hashing the shared secret text.
_fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(SHARED_SECRET.encode()).digest())) if ENCRYPTED else None

PREFIX = struct.Struct(">II")                       # two unsigned 32-bit numbers, big-endian
MAX_HEADER = 64 * 1024
MAX_PAYLOAD = MAX_FILE_MB * 1024 * 1024 * 3 // 2    # +50% room for encryption overhead


class ProtocolError(Exception):
    """Raised when the other side sends something invalid (too big, wrong key, not JSON)."""


def send_msg(sock, header, payload=b""):
    """Turn (header dict, payload bytes) into bytes and push them into the socket."""
    head = json.dumps(header).encode("utf-8")
    if ENCRYPTED:
        head = _fernet.encrypt(head)
        if payload:
            payload = _fernet.encrypt(payload)
    sock.sendall(PREFIX.pack(len(head), len(payload)) + head)
    if payload:
        sock.sendall(payload)


def recv_exact(sock, n):
    """recv() may return LESS than asked, so loop until we really have n bytes."""
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(min(65536, n - len(buf)))
        if not chunk:                               # empty = the other side closed the socket
            raise ConnectionError("connection closed")
        buf.extend(chunk)
    return bytes(buf)


def recv_msg(sock):
    """Read ONE full message. Returns (header dict, payload bytes)."""
    hlen, plen = PREFIX.unpack(recv_exact(sock, PREFIX.size))
    if hlen > MAX_HEADER or plen > MAX_PAYLOAD:    # protect the server from absurd sizes
        raise ProtocolError("message too large")
    head = recv_exact(sock, hlen)
    payload = recv_exact(sock, plen) if plen else b""
    try:
        if ENCRYPTED:
            head = _fernet.decrypt(head)
            if payload:
                payload = _fernet.decrypt(payload)
        header = json.loads(head.decode("utf-8"))
    except (InvalidToken, ValueError, UnicodeDecodeError):
        raise ProtocolError("bad message (wrong secret or encryption setting?)")
    if not isinstance(header, dict):
        raise ProtocolError("header is not a dict")
    return header, payload
