# Campus Chat

A multi-user, real-time chat application built with **Python socket programming** and a **tkinter** GUI.
One laptop runs the admin window (which contains the server); any number of approved clients connect to it over
the same Wi-Fi/LAN. Developed as the semester project for **Computer Networks (Lab)**, BS Software Engineering,
University of Engineering and Technology (UET) Lahore, KSK Campus.

![Architecture](docs/Architecture.png)

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Project Objectives](#2-project-objectives)
3. [Features](#3-features)
4. [Technologies and Libraries](#4-technologies-and-libraries)
5. [Project Architecture](#5-project-architecture)
6. [Project Folder Structure](#6-project-folder-structure)
7. [Installation](#7-installation)
8. [Configuration (shared secret)](#8-configuration-shared-secret)
9. [Running the Admin Application](#9-running-the-admin-application)
10. [Connecting Client Applications](#10-connecting-client-applications)
11. [Testing on Localhost and LAN](#11-testing-on-localhost-and-lan)
12. [Screenshots](#12-screenshots)
13. [Known Limitations](#13-known-limitations)
14. [Future Enhancements](#14-future-enhancements)
15. [Contributors](#15-contributors)

---

## 1. Project Overview

Behind a simple chat window are several networking ideas: a transport protocol (TCP), a way to find message
boundaries inside a byte stream, concurrent handling of many users, and an application protocol both sides
understand. Campus Chat implements these ideas in a complete application.

The administrator's laptop is the hub: the admin window hosts a `ChatServer`, every client opens **one TCP
connection** to it, and all traffic goes through the server. Clients never talk to each other directly. A new
user must be **approved by the administrator** before they can use any feature, and this rule is enforced on the
server, not only in the GUI.

The full write-up (design, socket code explained, test runs and screenshots) is in
[`docs/Project-Report.pdf`](docs/Project-Report.pdf).

## 2. Project Objectives

- Build a multi-user chat system using Python TCP sockets (client-server architecture).
- Design a framing protocol that reliably separates messages and carries binary data.
- Handle multiple simultaneous clients using threads and thread-safe queues.
- Implement group chat with rooms, private chat, and file, image and voice-message sharing.
- Add an administrator approval workflow enforced on the server.
- Provide delivery and read receipts, and deliver private messages to users who were offline.
- Provide graphical interfaces for the administrator and the users, with network code kept separate from GUI code.
- Add optional features: message encryption and one-to-one voice/video call signalling.

## 3. Features

| Area | What it does |
|---|---|
| **Admin approval** | Every new connection waits as *pending*; the admin can **Approve**, **Reject** or later **Remove access**. The server refuses all commands from unapproved clients. |
| **Rooms** | Everyone starts in `General`. Users can create or join other rooms; empty rooms are removed automatically. Group messages only reach members of the sender's room. |
| **Private messaging** | One-to-one messages that are delivered to the named user only. |
| **File sharing** | Files, images, videos and voice-message files up to 25 MB (`MAX_FILE_MB`), sent as binary payloads with exact-byte reads. PNG/GIF previews in chat (JPG/WebP with Pillow). |
| **Delivery / read ticks** | ✓ sent (server has it) → ✓✓ delivered → blue ✓✓ read. In rooms, ticks advance only when *all* members have reached that state. |
| **Offline inbox** | Private messages to a known-but-offline user are queued (max 100 messages / 60 MB per user) and delivered when the admin approves that user again. |
| **Calls** | One-to-one voice/video call signalling (invite / accept / decline / end) with call media relayed through the server. |
| **Admin tools** | Start/stop the server, pending and online lists, announcements to all users, live event log, shows the LAN IP to give to users. |
| **Encryption (optional)** | Header and payload are encrypted with Fernet (AES-128 + integrity check) using a key derived from a shared secret. |
| **Threading** | One reader thread and one writer thread (with a queue) per client, so one slow client cannot freeze the others. |

> **What has and has not been verified:** group/private chat, rooms, files, ticks, offline inbox, admin approval,
> encryption and call *signalling* have been exercised (see [Testing](#11-testing-on-localhost-and-lan)).
> **Live audio, live video and microphone recording were not verified on real hardware**, and the multi-laptop LAN
> setup was not tested during the project. Please treat those as experimental.

## 4. Technologies and Libraries

**Python 3.8 or newer** (the code uses the walrus operator). Developed on Windows; tkinter and sockets are
cross-platform, so Linux and macOS should also work.

| Required | Purpose |
|---|---|
| `cryptography` | Fernet encryption in `protocol.py`. Needed while `USE_ENCRYPTION = True` (the default). |

| Optional | Purpose |
|---|---|
| `sounddevice` | Live microphone/speaker for voice calls and recording voice messages. |
| `opencv-python` | Webcam capture for video calls. |
| `pillow` | Preview JPG/WebP images in chat. |

Standard-library modules used (nothing to install): `socket`, `threading`, `queue`, `struct`, `json`, `hashlib`,
`base64`, `tkinter`, `re`, `uuid`, `time`, `wave`, `mimetypes`, `tempfile`, `collections`.

## 5. Project Architecture

```
 Client A ─┐                              ┌─ Client C
 (client_gui + client_net)                │
 Client B ─┼── TCP (JSON header +   ──►  Admin laptop: admin_gui.py ──► server_core.ChatServer
           │   binary payload, optionally │   (approval, rooms, private msgs, files,
           │   Fernet-encrypted)          │    ticks, offline inbox, call relay)
 Client D ─┘                              └─ ...
```

The code is split into layers, each with one job:

| Layer | Files | Responsibility |
|---|---|---|
| Configuration | `config.py` | Port, encryption switch, shared secret, size limits, media settings. |
| Protocol | `protocol.py` | Turns a dict plus optional bytes into a framed, optionally encrypted message and back. |
| Server logic | `server_core.py` | No GUI code. Reports events via callbacks. |
| Client network | `client_net.py` | No tkinter code. Hands received messages to the GUI through a queue. |
| Presentation | `admin_gui.py`, `client_gui.py`, `chat_list.py`, `call_window.py`, `theme.py` | Windows and widgets. |
| Call media | `call_media.py` | Microphone, speaker and webcam threads. |

**Wire format** (TCP has no message boundaries, so the project defines its own):

```
[ 4 bytes: header size ][ 4 bytes: payload size ][ header (JSON) ][ payload (raw bytes) ]
```

The receiver always reads an exact number of bytes, so a large file can never arrive "half finished".
**GUI safety:** network threads only fill a `Queue`; a `poll()` method on the main thread does all the drawing.

> TCP carries all chat, file and call traffic. A UDP socket is used in exactly one place, `config.local_ip()`,
> only to discover the machine's LAN address (nothing is sent).

## 6. Project Folder Structure

```
Campus-Chat/
├── README.md
├── requirements.txt
├── .gitignore
│
├── src/
│   ├── config.py          # all settings (port, encryption, secret, limits)
│   ├── protocol.py        # message framing + Fernet encryption
│   ├── server_core.py     # ChatServer: threads, approval, rooms, files, ticks, offline inbox, calls
│   ├── client_net.py      # ChatClient: socket + receive thread (no GUI)
│   ├── admin_gui.py       # admin window (entry point for the server)
│   ├── client_gui.py      # user window (entry point for clients)
│   ├── chat_list.py       # left chat list: avatars, previews, unread badges
│   ├── call_window.py     # call screen (ringing / active)
│   ├── call_media.py      # live audio/video threads
│   └── theme.py           # colours, fonts, widget helpers
│
├── tests/
│   └── test_protocol_smoke.py   # headless end-to-end test (no GUI needed)
│
└── docs/
    ├── Project-Report.pdf       # full project report
    ├── Project-Report.docx      # editable source of the report
    ├── Architecture.png         # client-server architecture diagram
    └── screenshots/             # 26 screenshots of the running application
```

The `downloads/` folder (files received through the chat) is created at run time next to `src/` and is git-ignored.

## 7. Installation

1. Install **Python 3.8+** (on Windows tkinter is included; on Debian/Ubuntu run `sudo apt install python3-tk`).
2. Get the project and open a terminal in its folder:
   ```bash
   git clone https://github.com/mkdevs26/Campus-Chat.git
   cd Campus-Chat
   ```
3. (Recommended) create a virtual environment:
   ```bash
   python -m venv venv
   venv\Scripts\activate          # Windows
   source venv/bin/activate       # Linux / macOS
   ```
4. Install the **required** dependency:
   ```bash
   pip install -r requirements.txt
   ```
5. Install any **optional** extras you want:
   ```bash
   pip install sounddevice        # live voice calls + recording voice messages
   pip install opencv-python      # live video calls (webcam)
   pip install pillow             # JPG/WebP image preview
   ```
   On Linux, `sounddevice` also needs the PortAudio library (`sudo apt install libportaudio2`).

**Without encryption:** set `USE_ENCRYPTION = False` in `src/config.py` on **all** laptops; `cryptography` is then
not needed.

## 8. Configuration (shared secret)

Every laptop must use the **same** `PORT`, `USE_ENCRYPTION` and shared secret, otherwise decryption fails and the
connection is dropped immediately (the symptom is an instant disconnect or "bad message").

The secret is **not stored in the repository**. `src/config.py` reads it from the environment variable
`CAMPUS_CHAT_SECRET`. Set the same value in the terminal before starting the admin or a client:

```bash
# Windows PowerShell
$env:CAMPUS_CHAT_SECRET = "pick-a-long-class-secret"

# Windows CMD
set CAMPUS_CHAT_SECRET=pick-a-long-class-secret

# Linux / macOS
export CAMPUS_CHAT_SECRET="pick-a-long-class-secret"
```

If the variable is not set, a public placeholder is used so a quick single-laptop test still works, and a warning
is printed in the terminal. **Do not use the placeholder for a real session.** Never commit a real secret.

Other settings (`PORT`, `SERVER_IP`, `MAX_FILE_MB`, audio/video parameters) are plain constants in
[`src/config.py`](src/config.py).

## 9. Running the Admin Application

From the project root:

```bash
python src/admin_gui.py
```

Click **Start server**. The status changes to *Running*, the header shows the LAN address to give to users
("Give users this IP") and whether encryption is ON. Incoming users appear under **Pending requests**; select a
name and click **Approve** or **Reject**. Use **Remove access** to disconnect a user later and the announcement
box to message everyone.

## 10. Connecting Client Applications

On each client laptop (or in more terminals on the same laptop), from the project root:

```bash
python src/client_gui.py
```

Enter the **Server IP** (use `127.0.0.1` on the admin's own laptop), keep the port (default `5555`), type a unique
username (2–20 letters, digits or `_`) and click **Request access**. Wait for the admin to approve you, then pick a
room or a person on the left and start chatting. Use **+ Attach** for files, **Voice msg** for a voice message, and
**Voice call / Video call** inside a private chat.

### Message ticks

| You see | Meaning |
|---|---|
| ✓ (grey) | The server has your message but the receiver is **offline** (it waits in their inbox). |
| ✓✓ (grey) | **Delivered**: the receiver's app got it but they are not looking at that chat. |
| ✓✓ (blue) | **Read**: the receiver opened that chat while the window was focused. |

## 11. Testing on Localhost and LAN

### Localhost (one laptop)

1. Terminal 1: `python src/admin_gui.py` → **Start server**.
2. Terminals 2–4: `python src/client_gui.py`, server IP `127.0.0.1`, a different username in each → **Request access**.
3. In the admin window approve each name.

### LAN (several laptops)

1. Put all laptops on the same Wi-Fi/LAN.
2. On the admin laptop allow Python through Windows Firewall (**Private network**), run `python src/admin_gui.py`
   and read the address under "Give users this IP".
3. Copy the project folder to the other laptops, set the **same** `CAMPUS_CHAT_SECRET` and `config.py` values on
   all of them, run `python src/client_gui.py`, and type the admin laptop's address in **Server IP**.

> The LAN setup is supported by the design but was not tested during the project.

### Automated smoke test

```bash
python tests/test_protocol_smoke.py
```

This starts a real server on a free localhost port, connects real clients and checks 18 behaviours: approval
enforcement, group and private messages, rooms, byte-exact file transfer, path-traversal protection, read ticks,
call signalling and media relay, the offline inbox, and username validation. It needs no GUI and no audio/video
hardware. It does **not** cover the tkinter windows or live audio/video.

### Troubleshooting

| Problem | Fix |
|---|---|
| Could not connect | Server not started, wrong IP/port, different Wi-Fi, or firewall. |
| Instant disconnect / "bad message" | `USE_ENCRYPTION` or the shared secret differs between laptops. |
| `USE_ENCRYPTION is True but 'cryptography' is missing` | `pip install -r requirements.txt`, or set `USE_ENCRYPTION = False` everywhere. |
| Blue ticks never appear | The receiver must have that chat open **and** the window focused. |
| No sound in a call | `pip install sounddevice`, allow microphone access (Linux: install PortAudio). |

## 12. Screenshots

All screenshots below come from the project report and were captured from the running application (one admin
window and up to four clients on one machine).

| | |
|---|---|
| ![Admin: server running](docs/screenshots/02-admin-server-running.png) | ![Client login](docs/screenshots/03-client-login.png) |
| **Admin console**: server running, encryption ON | **Client login**: server IP, port, username |
| ![Pending requests](docs/screenshots/05-admin-pending-requests.png) | ![Users approved](docs/screenshots/06-admin-users-approved.png) |
| **Admin approval**: pending requests | **After approval**: online users and log |
| ![Group chat with read ticks](docs/screenshots/08-group-chat-read-ticks.png) | ![Private chat read ticks](docs/screenshots/12-private-chat-read-ticks.png) |
| **Group chat** with read ticks | **Private chat** with read ticks |
| ![File sharing](docs/screenshots/14-file-sharing-receiver.png) | ![Room Project](docs/screenshots/16-room-project-creator.png) |
| **File, image and voice-message sharing** | **Rooms**: a separate room called Project |

<details>
<summary>More screenshots (calls, announcements, offline delivery, errors)</summary>

| | |
|---|---|
| ![Call ringing](docs/screenshots/19-call-ringing.png) | ![Call connected](docs/screenshots/20-call-connected.png) |
| Call ringing (caller / callee) | Connected call — shown as "Simulated call" because no audio device was available on the test machine |
| ![Announcement](docs/screenshots/22-admin-announcement.png) | ![Offline message](docs/screenshots/23-offline-message-one-tick.png) |
| Admin announcement | Message to an offline user (one grey tick) |
| ![Offline delivery](docs/screenshots/24-offline-delivery-on-reconnect.png) | ![Login errors](docs/screenshots/25-login-error-messages.png) |
| Delivery after reconnect and re-approval | Login error messages |

The complete set of 26 screenshots is in [`docs/screenshots/`](docs/screenshots/).

</details>

## 13. Known Limitations

These are taken from the source code and the project report:

- **Memory only:** approvals, rooms, offline messages and tracked message state are lost when the server stops.
- **No accounts or passwords:** identity is a username approved by the admin.
- **One shared secret** for everybody, stored on every laptop; the server can read all traffic. This protects against
  casual sniffing on Wi-Fi, not user-to-user privacy. There is no TLS.
- **Files are held in memory** and sent in one message (25 MB limit); no progress bar, resume, or receiver consent prompt.
- **Offline inbox** holds private messages only (not room messages), max 100 messages / 60 MB per user.
- **Calls are one-to-one only**, video is small (200×150, 6 fps), and a ringing callee is not treated as busy (the one
  failing check in the report's protocol tests).
- **Live audio, video and microphone recording were not verified** on real hardware; the **LAN deployment was not tested**.
- Some shared dictionaries (`known`, `offline_q`) are accessed outside the server lock in `approve()` and `_send_private`.
- Designed for class-sized groups (tested with 30 clients), not thousands of users.

## 14. Future Enhancements

- Mark the callee as busy as soon as an invite is sent.
- User accounts with salted password hashes, and TLS (`ssl`) instead of one shared secret.
- Persist users, rooms and messages in a database.
- Chunked file transfer with progress bar and an accept/decline prompt.
- Hold the server lock around all shared dictionaries; add more automated unit tests.
- Verify and tune live audio/video on real hardware; add group calls.
