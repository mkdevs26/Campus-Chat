"""Headless smoke test for Campus Chat (no GUI, no extra hardware needed).

Starts a real ChatServer on a free localhost port and connects real ChatClient
objects to it. Run from the project root:

    python tests/test_protocol_smoke.py

It checks: approval enforcement, group + private messages, rooms, file transfer,
delivery/read ticks, the offline inbox, call signalling and path-traversal safety.
Live audio/video and the tkinter windows are NOT covered here.
"""
import os
import queue
import socket
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from client_net import ChatClient          # noqa: E402
from server_core import ChatServer         # noqa: E402

results = []


def check(name, ok):
    results.append((name, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + name)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_for(client, pred, timeout=3):
    """Read the client's inbox until pred(header, payload) is true; return that message or None."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            h, p = client.inbox.get(timeout=0.2)
        except queue.Empty:
            continue
        if pred(h, p):
            return h, p
    return None


def connect(port, name):
    c = ChatClient()
    c.connect("127.0.0.1", port, name)
    return c


def main():
    port = free_port()
    srv = ChatServer("127.0.0.1", port, on_event=lambda t: None)
    srv.start()
    time.sleep(0.2)

    alice, bob = connect(port, "alice"), connect(port, "bob")
    time.sleep(0.3)
    check("clients appear in the pending list", set(srv.pending()) == {"alice", "bob"})

    # approval is enforced on the server
    alice.send({"type": "group_msg", "text": "sneaky", "mid": "m0"})
    check("unapproved client is refused",
          wait_for(alice, lambda h, p: h.get("type") == "error") is not None)

    srv.approve("alice")
    srv.approve("bob")
    check("approved status delivered", wait_for(alice, lambda h, p: h.get("status") == "approved"))
    wait_for(bob, lambda h, p: h.get("status") == "approved")
    check("both users online", set(srv.online()) == {"alice", "bob"})

    # group message + ticks
    alice.send({"type": "group_msg", "text": "hello room", "mid": "m1"})
    got = wait_for(bob, lambda h, p: h.get("type") == "group_msg" and h.get("text") == "hello room")
    check("group message delivered to other member", got)
    check("sender receives 'sent' ack",
          wait_for(alice, lambda h, p: h.get("type") == "ack" and h.get("state") == "sent"))
    bob.send({"type": "receipt", "state": "read", "mids": ["m1"]})
    check("read receipt turns into 'read' ack for sender",
          wait_for(alice, lambda h, p: h.get("type") == "ack" and h.get("state") == "read"))

    # private message
    alice.send({"type": "private", "to": "bob", "text": "psst", "mid": "m2"})
    check("private message delivered",
          wait_for(bob, lambda h, p: h.get("type") == "private" and h.get("text") == "psst"))

    # rooms
    alice.send({"type": "join_room", "room": "Project"})
    check("room created and joined",
          wait_for(alice, lambda h, p: h.get("type") == "joined" and h.get("room") == "Project"))
    bob.send({"type": "group_msg", "text": "General only", "mid": "m3"})
    leaked = wait_for(alice, lambda h, p: h.get("type") == "group_msg" and h.get("text") == "General only", 1)
    check("room messages stay inside their room", leaked is None)

    # private file transfer (binary payload, exact bytes) + path traversal safety
    data = os.urandom(200_000)
    alice.send({"type": "file", "to": "bob", "kind": "file", "filename": "../../evil.bin", "mid": "m4"}, data)
    got = wait_for(bob, lambda h, p: h.get("type") == "file", 5)
    check("file arrives byte-for-byte", got and got[1] == data)
    check("file name is stripped of folders", got and got[0].get("filename") == "evil.bin")

    # call signalling
    alice.send({"type": "call", "to": "bob", "action": "invite", "media": "audio"})
    check("call invite reaches callee",
          wait_for(bob, lambda h, p: h.get("type") == "call" and h.get("action") == "invite"))
    bob.send({"type": "call", "to": "alice", "action": "accept"})
    check("call accept reaches caller",
          wait_for(alice, lambda h, p: h.get("type") == "call" and h.get("action") == "accept"))
    alice.send({"type": "call_media", "kind": "audio"}, b"\x01\x02\x03")
    got = wait_for(bob, lambda h, p: h.get("type") == "call_media")
    check("call media is relayed to partner", got and got[1] == b"\x01\x02\x03")
    alice.send({"type": "call", "to": "bob", "action": "end"})

    # offline inbox: bob leaves, alice writes, bob returns and is approved again
    bob.close()
    time.sleep(0.5)
    alice.send({"type": "join_room", "room": "General"})
    alice.send({"type": "private", "to": "bob", "text": "while you were away", "mid": "m5"})
    time.sleep(0.3)
    bob2 = connect(port, "bob")
    time.sleep(0.3)
    srv.approve("bob")
    check("offline private message delivered after re-approval",
          wait_for(bob2, lambda h, p: h.get("text") == "while you were away", 4))

    # duplicate / invalid usernames are refused with status "rejected" and a reason
    dup = connect(port, "BOB")      # names are unique case-insensitively
    got = wait_for(dup, lambda h, p: h.get("status") == "rejected")
    check("duplicate username rejected", got and "in use" in got[0].get("text", ""))
    bad = connect(port, "x y!")
    got = wait_for(bad, lambda h, p: h.get("status") == "rejected")
    check("invalid username rejected", got and "2-20" in got[0].get("text", ""))

    srv.stop()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
