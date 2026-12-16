# P0.5 · Synchronized watch party

One local FastAPI/Uvicorn process, two independent paths. Each browser requests
the same static VOD playlist and MPEG-TS objects over HTTP. The WebSocket
carries JSON room state and timing messages. A slow guest can rebuffer or
seek without holding up anyone else's media download. No previous lab needs
to run or be imported.

## Reproduce

Use Python 3.12, FFmpeg and FFprobe 7.1.5 with libx264, AAC, lavfi, drawtext,
a discoverable monospace font and the HLS muxer. Use Node 24/npm 11 for
the locked local HLS.js fallback and JS assertions. Python dependencies
are pinned in requirements.txt. browser.txt includes those plus Playwright.
Use approved local wheels and Chromium on PATH as chromium or the matching
Playwright browser. An already prepared Python environment can skip venv
and pip. The npm command uses a pre-populated cache for hls.js 1.6.13
(official npm tarball and SHA-512 integrity in package-lock.json).
If offline artifacts are absent, get approval before fetching dependencies.

Linux, starting at repository root

```sh
cd experiments/05-watch-party
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --find-links /path/to/wheels -r browser.txt
npm ci --offline --ignore-scripts --no-audit --no-fund
python package_vod.py
python -m unittest -v
node test_sync.js
python check_party.py
python record_demo.py
python party.py
```

Windows PowerShell, starting at repository root

```powershell
Set-Location experiments/05-watch-party
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install --no-index --find-links C:\wheels -r browser.txt
npm.cmd ci --offline --ignore-scripts --no-audit --no-fund
& $python package_vod.py
& $python -m unittest -v
node test_sync.js
& $python check_party.py
& $python record_demo.py
& $python party.py
```

Use your wheel directory and add --cache with your npm cache path if needed.
On this cloud machine use python3 and add `--cache /tmp/streamx-npm` to npm ci.
Stop serving before regenerating. Packaging replaces reserved output files
after validating a temporary build. The 60 s, 640×360, 24 fps test pattern
has burned-in timestamps and a 440 Hz tone. Two-second closed GOPs use
48 frames and disabled scene cuts. Each TS object starts with a keyframe.
Validation checks ordered relative paths, EXTINF, sequence zero, target
duration, VOD, ENDLIST, frame timing, AAC sample continuity and a fresh
full decode of each segment. The playlist parser accepts this exact profile.

### Local preview

1. On the server machine open `http://127.0.0.1:8050/` and choose Create a room.
2. In another tab open `http://127.0.0.1:8050/?engine=hlsjs` and enter the
   12-character ID. The default prefers native HLS where supported.
3. Use the host's Play, Pause, seek slider and Restart. Restart seeks to zero
   preserving the current play/pause mode. Each viewer can unmute locally.
   If autoplay fails, press Enable playback. The player starts muted.
4. Inspect events and compare the timecode, expected position and signed drift.
   The player time is the media element's clock, not a measurement of photons
   reaching the display. Open DevTools Network to inspect m3u8, ts and ws.
   Do not share raw socket traces as private admission frames include credentials.
5. Leave room ends the host's room immediately. Ctrl+C stops the server.
   A restart loses all rooms. Create a new room if room_not_found appears.
   Missing media requires rerunning the packager. A missing JS fallback
   requires restoring the pinned npm package.

## Authority and the two clocks

rooms.py holds one Room per random room ID. Only its original host connection
can update playback. A state S contains room_id, media_id (timecode-60),
host_id, active participant UUIDs and count, position in seconds, playing,
rate (1), revision and anchor in monotonic server seconds. Each snapshot
projects position to its own anchor. The stored position and anchor only change
when playback changes. No frame-by-frame server broadcast is necessary.

The server reads time.monotonic(). Each tab reads performance.now()/1000.
Their zeros differ. For a request sent at local t0 and reply received at t1,
the tab estimates RTT = t1 − t0 and offset = server_time − (t0 + t1)/2.
Four startup probes and one every three seconds feed a rolling set of eight.
Use the smallest RTT to reduce queueing bias. Offset maps the browser clock
into server time and can be thousands of seconds. It is not network latency.
Asymmetric paths, background timers, decoding and rendering can still add error.

While playing, expected = min(60, position + max(0, localNow + offset − anchor)
× rate). Paused state holds position. Signed drift = actual − expected.
Every 100 ms, sync.js chooses a correction. Adjust thresholds there.

| Absolute error | Decision |
|---|---|
| Under 100 ms while steady | Stay at 1× |
| 100–500 ms | Behind uses 1.05×, ahead uses 0.95× until below 60 ms |
| Above 500 ms | Seek locally to the projected time |
| Paused | Pause and align if off by more than 40 ms |

Hysteresis avoids speed oscillation. Automatic seeks have an 800 ms cooldown
unless a new command arrives. Wait for media readiness, skip during seeking,
restore 1× on recovery and never send room commands from player events.
An unavailable guest remains local to that tab. Playback ends at 60 s with
one revision increment and a paused state. Play at the end starts at zero.

## Protocol v1

Each client JSON text message contains exactly v (integer 1), type, event_id
(canonical lowercase UUID), payload (object). Server events have their own
UUID and also include server_time (monotonic seconds) and request_id (source
event UUID, null for spontaneous events or an invalid envelope). Unknown
fields, duplicate keys, wrong types and nonfinite numbers are rejected.
S below denotes the complete state described above, sent as payload fields.

| Type | Direction and authorization | Payload and transition |
|---|---|---|
| room.create | Unassigned client → server | Empty. Create paused room at zero, assign host. |
| room.join | Unassigned client → server | room_id, optional private token for recovery. New arrivals are guests. |
| room.snapshot | Server → admitted peer only | S, participant_id, private token. Install current state. |
| room.participant_joined | Server → existing members | S and participant_id. Refresh roster. |
| room.participant_left | Server → remaining members | S and participant_id. Refresh roster, pause on host loss. |
| room.leave | Member → server, server → affected clients | Empty request. Release seat. Response reason left or host_left. |
| playback.play | Host → server | revision. Resume or replay from end. |
| playback.pause | Host → server | revision. Freeze projected position. |
| playback.seek | Host → server | revision and finite position in seconds clamped to 0–60. Seeking to end pauses. |
| playback.state | Server → room or stale sender | S. Apply latest state without echoing a command. |
| clock.sync.request | Any connection → server | Empty. Trigger timestamped reply. |
| clock.sync.response | Server → requester | Empty. Match request_id against pending probes. |
| heartbeat.ping | Server → peer | Empty every 5 s. Close 4001 if unanswered by next tick. |
| heartbeat.pong | Peer → server | ping_id matching outstanding ping. |
| error | Server → requester only | code, e.g. invalid_event, host_only, stale_revision, room_full or session_expired. |

Authorization, expected revision comparison, mutation and nonblocking fan-out
run without an await on one event loop. Two commands with the same revision
cannot both win. Host controls wait for a correlated reply before sending the next command. Each accepted playback command increments revision. Stale
senders get an error and current state. Membership may update at equal
revision. Clients reject other rooms, lower revisions and older equal-revision
anchors. The 100 ms server sweep handles deadlines even without inbound events.

## Recovery and safety

A server-issued 256-bit random token lives only in the current page's memory.
The server retains a SHA-256 digest and checks it against the requested room.
Only a disconnected seat can resume. The inspector omits tokens. Reloading
the whole page discards the token. The room ID permits guest entry only.
Unexpected loss reserves that seat for 15 seconds after detection. Host loss
pauses the room immediately on detection. No guest inherits authority. A
returning host must press Play. Host expiry closes the room, including an
otherwise empty room. Guest expiry releases its reserved slot. Intentional
leave stops retries. Six jittered retries start at 250–500 ms and peak at
2–4 s. A heartbeat resets the attempt counter. Manual reconnect remains
available. Reconnection resets clock samples and installs a fresh snapshot.

Loopback only. Origin must exactly match the local HTTP origin using
127.0.0.1 or localhost and the active port. Invalid origins and excess sockets
are rejected before upgrade. Max 32 connections, 8 rooms and 6 reserved
or active seats per room. Per socket limits are 4096 bytes per incoming text
message, 20 messages per rolling second, 32 queued events and a two-second
write timeout. Each writer is independent. A congested peer closes with
1013. Tasks are cancelled and awaited on exit. Media routes use fixed names,
symlink checks and a 4 MiB file cap. UI uses textContent and local scripts.
No TLS, account identity, persistent storage or cross-process coordination.
Origin is a browser check. The local synthetic media is readable without
joining. This is unsuitable for private content or public deployment.

## Verification and licenses

test_party.py exercises deterministic time, decoding and real sockets.
test_sync.js runs the browser's actual math under Node. check_party.py uses
four Chromium contexts, with a forced HLS.js guest and native-first peers.
It holds a guest media request, induces a local speed correction, and tests
one simulated autoplay denial. It writes evidence/observations.json and
screenshots. Each reported window contains five samples per tab, roughly
120 ms apart after convergence. Samples use each tab's own server estimate,
not simultaneous cross-screen measurements. record_demo.py captures two
dashboards concurrently and encodes a silent side-by-side MP4. Its frames
are sampled, so use the JSON for measurement. Generated evidence is ignored.

Dependency pins are in requirements.txt, browser.txt and package-lock.json.
FastAPI, Pydantic, pydantic-core, annotated-types, annotated-doc, typing-inspection,
AnyIO, h11 and pyee use MIT. Uvicorn, Starlette, websockets, idna, Click and
Windows-only Colorama use BSD-3-Clause. typing-extensions uses PSF-2.0.
Playwright and hls.js 1.6.13 use Apache-2.0. greenlet uses MIT and PSF-2.0.
Chromium and FFmpeg are external tools with their own licenses and notices.
The libx264-enabled FFmpeg build uses GPL components.
