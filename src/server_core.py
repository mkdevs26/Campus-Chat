"""server_core.py - the brain of the app (NO GUI code). Owner: Member 1 (Admin/Server).

THREADING MODEL (explain this to the lecturer!)
  * 1 accept thread   : waits for new connections.
  * 1 reader thread   : per client, blocks on recv() and handles that client's commands.
  * 1 writer thread   : per client, sends messages waiting in that client's outbox queue.
  Why a writer thread + queue? If one laptop has a slow Wi-Fi, sending to it must NOT freeze
  the thread that is serving everybody else. send() only drops the message into a queue
  (instant); the slow client's own writer thread does the real, slow sending.

SECURITY RULE: the SERVER decides who is approved. _dispatch() refuses every command from a
client whose status is not "approved", so a modified client cannot cheat.

CLIENT STATUS:  new -> pending -> approved   (or rejected / revoked -> disconnected)

MESSAGE TICKS (like WhatsApp)
  Every chat message carries a unique id ("mid"). The server remembers, per message, WHO must
  receive it ("need"), who confirmed delivery ("delivered") and who opened it ("read").
    sent      = 1 grey tick   : the server has the message (receiver offline / nobody there)
    delivered = 2 grey ticks  : every receiver's app confirmed it arrived
    read      = 2 BLUE ticks  : every receiver opened the chat and saw it
  Receivers send small {"type":"receipt"} messages; the server turns them into {"type":"ack"}
  messages for the sender.

OFFLINE USERS
  Everyone approved during this session is remembered in self.known. A private message to a
  known-but-offline user waits in self.offline_q and is delivered when that user is approved again.
"""
import os
import queue
import re
import socket
import threading
import time
from collections import OrderedDict

from config import DEFAULT_ROOM
from protocol import ProtocolError, recv_msg, send_msg

USER_RE = re.compile(r"^[A-Za-z0-9_]{2,20}$")        # allowed usernames
ROOM_RE = re.compile(r"^[A-Za-z0-9_\- ]{1,20}$")     # allowed room names
FILE_KINDS = ("file", "image", "video", "voice")


class Client:
    """Everything the server remembers about ONE connected laptop."""

    def __init__(self, sock, addr):
        self.sock, self.addr = sock, addr
        self.username = None
        self.status = "new"
        self.room = DEFAULT_ROOM
        self.calling = None                  # username we are ringing (not answered yet)
        self.call_peer = None                # Client we are in a live call with
        self.outbox = queue.Queue(maxsize=300)   # messages waiting to be sent to this client
        self.alive = True

    # ----- sending side: send() is instant, the writer thread does the slow part -----
    def start_writer(self):
        threading.Thread(target=self._writer, daemon=True).start()

    def _writer(self):
        while True:
            item = self.outbox.get()             # sleeps until something is queued
            if item == "CLOSE":                  # special marker: "flush everything, then hang up"
                break
            try:
                send_msg(self.sock, *item)
            except OSError:
                break
        self.kill()
        self.sock.close()

    def send(self, header, payload=b"", droppable=False):
        """Queue a message. droppable=True is for live audio/video: if the client is too
        slow we simply skip frames instead of building a huge backlog."""
        if not self.alive:
            return False
        try:
            self.outbox.put_nowait((header, payload))
            return True
        except queue.Full:
            if not droppable:
                self.kill()                      # a client that can't keep up gets disconnected
            return False

    def close_later(self):
        """Hang up AFTER earlier queued messages (e.g. 'you were rejected') were delivered."""
        try:
            self.outbox.put_nowait("CLOSE")
        except queue.Full:
            self.kill()

    def kill(self):
        self.alive = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # also wakes the reader thread stuck in recv()
        except OSError:
            pass


class ChatServer:
    def __init__(self, host, port, on_event=print, on_change=lambda: None):
        self.host, self.port = host, port
        self.on_event = on_event             # callback: text for the admin's event log
        self.on_change = on_change           # callback: "pending/online lists changed"
        self.clients = []                    # every registered Client
        self.rooms = {DEFAULT_ROOM}
        self.msgs = OrderedDict()            # mid -> delivery record (for the ticks), newest last
        self.known = {}                      # lowercase name -> name, everyone approved this session
        self.offline_q = {}                  # lowercase name -> [(header, payload)] waiting messages
        self.lock = threading.RLock()        # protects self.clients / self.rooms (many threads!)
        self.running = False
        self.sock = None

    # ------------------------------------------------------------------ start / stop
    def start(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # restart without waiting
        self.sock.bind((self.host, self.port))
        self.sock.listen()
        self.sock.settimeout(1)              # accept() wakes every second so stop() can end the loop
        self.running = True
        threading.Thread(target=self._accept_loop, daemon=True).start()
        self.log(f"Server started on port {self.port}")

    def stop(self):
        self.running = False
        with self.lock:
            clients = list(self.clients)
        for c in clients:
            c.send({"type": "server_stop"})
            c.close_later()
        time.sleep(0.3)                      # give writer threads a moment to flush
        if self.sock:
            self.sock.close()
        self.log("Server stopped")

    def log(self, text):
        self.on_event(f"{time.strftime('%H:%M:%S')}  {text}")

    # ------------------------------------------------------------------ connections
    def _accept_loop(self):
        while self.running:
            try:
                conn, addr = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            c = Client(conn, addr)
            c.start_writer()
            threading.Thread(target=self._handle, args=(c,), daemon=True).start()

    def _handle(self, c):
        """Reader thread of one client."""
        try:
            c.sock.settimeout(None)
            header, _ = recv_msg(c.sock)
            if header.get("type") != "request_access":      # first message MUST be an access request
                return
            err = self._register(c, header.get("username", ""))
            if err:
                c.send({"type": "status", "status": "rejected", "text": err})
                return
            while self.running:                              # main loop: one command at a time
                header, payload = recv_msg(c.sock)
                self._dispatch(c, header, payload)
        except (ProtocolError, OSError, ValueError):
            pass                                             # bad data / disconnect -> just clean up
        finally:
            self._cleanup(c)                                 # ALWAYS runs, so the online list stays correct

    def _register(self, c, name):
        """Validate the username and put the client in the PENDING queue."""
        name = str(name).strip()
        if not USER_RE.match(name):
            return "Username must be 2-20 letters, digits or _"
        with self.lock:
            if any(o.username and o.username.lower() == name.lower() for o in self.clients):
                return "Username already in use"
            c.username, c.status = name, "pending"
            self.clients.append(c)
        self.log(f"{name} ({c.addr[0]}) requested access")
        c.send({"type": "status", "status": "pending"})
        self.on_change()
        return None

    def _cleanup(self, c):
        """Remove a client that left (closed window, lost Wi-Fi, was rejected...)."""
        with self.lock:
            listed = c in self.clients
            if listed:
                self.clients.remove(c)
        c.close_later()
        if listed:
            self._end_calls_of(c)            # only clients that were really registered
            if c.status == "approved":
                self._announce(c.room, f"{c.username} left the chat")
            self._prune_rooms()
            self._broadcast_users()
            self.log(f"{c.username} disconnected")
            self.on_change()

    def _end_calls_of(self, c):
        """If a client vanishes during a call/ringing, tell the other person."""
        peer = c.call_peer
        if peer:
            peer.call_peer = None
            peer.send({"type": "call", "from": c.username, "action": "end"})
        with self.lock:
            others = list(self.clients)
        for o in others:
            if o.calling and o.calling == c.username:        # someone was ringing the one who left
                o.calling = None
                o.send({"type": "call", "from": c.username, "action": "decline"})

    # ------------------------------------------------------------------ commands from users
    def _dispatch(self, c, h, payload):
        if c.status != "approved":                           # <<< THE APPROVAL CHECK <<<
            c.send({"type": "error", "text": "You are not approved by the admin"})
            return
        handlers = {"group_msg": self._group_msg, "private": self._private, "file": self._file,
                    "join_room": self._join, "leave_room": self._leave,
                    "call": self._call, "call_media": self._call_media,
                    "receipt": self._receipt}
        fn = handlers.get(h.get("type"))
        if fn:
            fn(c, h, payload)
        else:
            c.send({"type": "error", "text": "Unknown command"})

    # ----- small helpers -----
    def _members(self, room):
        with self.lock:
            return [o for o in self.clients if o.status == "approved" and o.room == room]

    def _find(self, name):
        """Find an APPROVED, online user by name (case-insensitive)."""
        with self.lock:
            for o in self.clients:
                if o.status == "approved" and o.username.lower() == str(name).lower():
                    return o
        return None

    def _announce(self, room, text, exclude=None):
        for o in self._members(room):
            if o is not exclude:
                o.send({"type": "system", "text": text})

    # ----- messaging + ticks -----
    @staticmethod
    def _mid(h):
        """The message id chosen by the sending client (must be a short string)."""
        mid = h.get("mid")
        return mid if isinstance(mid, str) and 1 <= len(mid) <= 40 else None

    def _track(self, c, mid, need_names):
        """Start following one message: remember who must receive it, tell the sender
        'sent' (first grey tick)."""
        if not mid:
            return
        with self.lock:
            if mid in self.msgs:                     # id already used: ignore (prevents tampering)
                return
            self.msgs[mid] = {"from": c.username.lower(), "state": "sent",
                              "need": {n.lower() for n in need_names},
                              "delivered": set(), "read": set()}
            while len(self.msgs) > 2000:             # keep memory small
                self.msgs.popitem(last=False)
        c.send({"type": "ack", "mid": mid, "state": "sent"})

    def _receipt(self, c, h, _):
        """A receiver says 'delivered' or 'read' for some messages -> update ticks."""
        state, me = h.get("state"), c.username.lower()
        if state not in ("delivered", "read"):
            return
        for mid in list(h.get("mids", []))[:200]:
            with self.lock:
                rec = self.msgs.get(mid)
                if not rec or me not in rec["need"]:
                    continue
                rec["delivered"].add(me)             # 'read' also means 'delivered'
                if state == "read":
                    rec["read"].add(me)
                new = ("read" if rec["read"] >= rec["need"] else
                       "delivered" if rec["delivered"] >= rec["need"] else "sent")
                changed, rec["state"], sender = new != rec["state"], new, rec["from"]
            if changed:                              # tell the SENDER (if still online)
                s = self._find(sender)
                if s:
                    s.send({"type": "ack", "mid": mid, "state": new})

    def _group_msg(self, c, h, _):
        """Group chat: forward ONLY to approved users who are in the SAME room."""
        text = str(h.get("text", ""))[:2000]
        if not text.strip():
            return
        mid = self._mid(h)
        others = [o for o in self._members(c.room) if o is not c]
        self._track(c, mid, [o.username for o in others])
        out = {"type": "group_msg", "from": c.username, "room": c.room, "text": text}
        if mid:
            out["mid"] = mid
        for o in others:
            o.send(out)

    def _private(self, c, h, _):
        out = {"type": "private", "from": c.username, "text": str(h.get("text", ""))[:2000]}
        mid = self._mid(h)
        if mid:
            out["mid"] = mid
        self._send_private(c, h.get("to"), out, b"", mid)

    def _send_private(self, c, name, out, payload, mid):
        """One-to-one delivery used by private text AND private files.
        Online -> forward now. Known but offline -> keep it in that user's inbox."""
        name = str(name or "").strip()
        lname = name.lower()
        out = {**out, "private": True}
        if lname == c.username.lower():
            c.send({"type": "error", "text": "You cannot message yourself"})
            return
        target = self._find(name)
        if target:
            self._track(c, mid, [target.username])
            target.send(out, payload)
        elif lname in self.known:
            if not self._enqueue(lname, out, payload):
                c.send({"type": "error", "text": "That user's offline inbox is full"})
                return
            self._track(c, mid, [self.known[lname]])     # stays at ONE tick until they come back
        else:
            c.send({"type": "error", "text": "Unknown user"})

    def _enqueue(self, lname, out, payload):
        with self.lock:
            q = self.offline_q.setdefault(lname, [])
            if len(q) >= 100 or sum(len(p) for _, p in q) + len(payload) > 60 * 1024 * 1024:
                return False
            q.append((out, payload))
            return True

    def _file(self, c, h, payload):
        """Files, images, videos and voice messages. Header = info, payload = the bytes."""
        kind = h.get("kind") if h.get("kind") in FILE_KINDS else "file"
        out = {"type": "file", "from": c.username, "kind": kind,
               # basename() removes folders so nobody can send '../../evil.exe' paths
               "filename": os.path.basename(str(h.get("filename", "file")))[:100]}
        mid = self._mid(h)
        if mid:
            out["mid"] = mid
        if h.get("to"):                                      # private file
            self._send_private(c, h["to"], out, payload, mid)
        else:                                                # file for the whole room
            out["room"] = c.room
            others = [o for o in self._members(c.room) if o is not c]
            self._track(c, mid, [o.username for o in others])
            for o in others:
                o.send(out, payload)

    # ----- rooms -----
    def _join(self, c, h, _):
        """Join a room. A room that does not exist yet is created automatically."""
        room = str(h.get("room", "")).strip()
        if not ROOM_RE.match(room):
            c.send({"type": "error", "text": "Room name: 1-20 letters/digits/space/-/_"})
            return
        with self.lock:
            old, c.room = c.room, room
            created = room not in self.rooms
            self.rooms.add(room)
        if created:
            self.log(f"Room '{room}' created by {c.username}")
        if old != room:
            self._announce(old, f"{c.username} left the room")
            self._announce(room, f"{c.username} joined the room", exclude=c)
        self._prune_rooms()
        c.send({"type": "joined", "room": room})
        self._broadcast_users()

    def _leave(self, c, h, _):
        self._join(c, {"room": DEFAULT_ROOM}, None)          # leaving = going back to General

    def _prune_rooms(self):
        """Delete rooms nobody is in (General always stays)."""
        with self.lock:
            used = {o.room for o in self.clients if o.status == "approved"}
            self.rooms = {DEFAULT_ROOM} | used

    def _broadcast_users(self):
        """Send everybody the fresh 'who is online / which rooms exist' list."""
        with self.lock:
            users = [{"name": o.username, "room": o.room}
                     for o in self.clients if o.status == "approved"]
            rooms = sorted(self.rooms)
            targets = [o for o in self.clients if o.status == "approved"]
            on = {u["name"].lower() for u in users}
            offline = sorted(n for l, n in self.known.items() if l not in on)
        for o in targets:
            o.send({"type": "users", "users": users, "rooms": rooms, "offline": offline})

    # ----- voice / video calls -----
    def _call(self, c, h, _):
        """Call SIGNALLING: invite -> accept/decline -> end. The server only passes these
        small control messages along and remembers who is talking to whom."""
        action = h.get("action")
        media = "video" if h.get("media") == "video" else "voice"
        target = self._find(h.get("to"))
        fail = {"type": "error", "call_failed": True}
        if target is None or target is c or action not in ("invite", "accept", "decline", "end"):
            c.send({**fail, "text": "Call failed: user not online"})
            return
        if action == "invite":
            if c.call_peer or c.calling or target.call_peer or target.calling:
                c.send({**fail, "text": f"{target.username} is busy"})
                return
            c.calling = target.username
        elif action == "accept":
            if target.calling != c.username:                 # nobody called you
                c.send({**fail, "text": "No call to accept"})
                return
            target.calling = None
            c.call_peer, target.call_peer = target, c        # the two are now connected
        elif action == "decline":
            if target.calling == c.username:
                target.calling = None
        elif action == "end":
            if c.calling == target.username:                 # caller cancelled while ringing
                c.calling = None
            if c.call_peer is target:
                c.call_peer = target.call_peer = None
        target.send({"type": "call", "from": c.username, "action": action, "media": media})

    def _call_media(self, c, h, payload):
        """Live audio/video packets: relayed ONLY to the call partner."""
        peer = c.call_peer
        if peer and h.get("kind") in ("audio", "video"):
            peer.send({"type": "call_media", "kind": h["kind"]}, payload, droppable=True)

    # ------------------------------------------------------------------ admin actions
    def _by_name(self, name, status):
        with self.lock:
            for o in self.clients:
                if o.username == name and o.status == status:
                    return o
        return None

    def pending(self):
        with self.lock:
            return [o.username for o in self.clients if o.status == "pending"]

    def online(self):
        with self.lock:
            return [o.username for o in self.clients if o.status == "approved"]

    def approve(self, name):
        c = self._by_name(name, "pending")
        if c:
            with self.lock:
                c.status, c.room = "approved", DEFAULT_ROOM
            c.send({"type": "status", "status": "approved", "room": DEFAULT_ROOM})
            self.known[name.lower()] = name
            for out, payload in self.offline_q.pop(name.lower(), []):   # messages sent while offline
                c.send(out, payload)
            self.log(f"Approved {name}")
            self._announce(DEFAULT_ROOM, f"{name} joined the chat", exclude=c)
            self._broadcast_users()
            self.on_change()

    def reject(self, name):
        c = self._by_name(name, "pending")
        if c:
            c.status = "rejected"
            c.send({"type": "status", "status": "rejected", "text": "The admin rejected your request"})
            c.close_later()
            self.log(f"Rejected {name}")

    def revoke(self, name):
        c = self._by_name(name, "approved")
        if c:
            c.status = "revoked"
            c.send({"type": "status", "status": "revoked", "text": "The admin removed your access"})
            c.close_later()
            self.log(f"Revoked {name}")

    def announce_all(self, text):
        """Admin broadcast to every approved user."""
        for o in list(self.clients):
            if o.status == "approved":
                o.send({"type": "system", "text": f"[Admin] {text}"})
        self.log(f"Announcement: {text}")
