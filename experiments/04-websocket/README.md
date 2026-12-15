# P0.4 · WebSocket fundamentals

Run one local server and open two tabs. Everyone connected sees every broadcast.
Use synthetic text only. There are no accounts, private channels, media or storage.

## Getting started

Use Python 3.12. The cloud image already had all required Linux packages.
The lab and tests make only loopback requests. The commands below assume
an approved local wheel directory and, for automation, an existing Chromium
installation on PATH named chromium or Playwright's matching browser.
If packages are missing, obtain approval before installing from any new source.
For server and Python tests alone, substitute requirements.txt for browser.txt.
Skip virtual environment creation and installation in an already prepared environment.

Linux, from the repository root

```sh
cd experiments/04-websocket
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --find-links /path/to/wheels -r browser.txt
python -m unittest -v
python check_ws_browser.py
python app.py
```

Windows PowerShell, from the repository root

```powershell
Set-Location experiments/04-websocket
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --find-links C:\wheels -r browser.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe check_ws_browser.py
.\.venv\Scripts\python.exe app.py
```

1. On the server machine open `http://127.0.0.1:8040/` twice. Use the served
   page, since opening index.html from disk gives the wrong Origin.
2. In DevTools select Network → WS before clicking Connect in each tab.
   Look for two distinct IDs, count 2 and a joined event on the earlier tab.
3. Send text from either tab. Match the outgoing event_id to the incoming
   request_id in both tabs. Observe a heartbeat every five seconds.
4. Disconnect one tab. Its retry display stays idle. The other sees count 1.
   GET /health returns status ok and the active connections count.
5. Stop with Ctrl+C. To see recovery, restart promptly while a tab is still
   connected. If retries are exhausted click Connect again. If port 8040
   is busy, stop your previous instance. Automated tests bind ephemeral ports.

## Reading the dashboard

Select a row to inspect the complete event. Clear logs removes the two
event lists, inspector selection and lifecycle history locally without
disconnecting or affecting other tabs. All three lists retain at most
80 entries each. The timeline records local observation times. The server
timestamps in the inspector are UTC.

Echo RTT starts at performance.now() immediately before sending a serialized
message. It ends at entry to the browser message callback for the same
request_id from the same connection ID. Only the latest matching echo is
shown. At most 32 outstanding IDs are kept and disconnect clears them.
This includes browser scheduling, loopback transport, server validation,
fan-out and queueing. It does not measure when another browser renders.
The heartbeat is a separate liveness check. A dash means no sample yet.

The browser test saves screenshots/client-A.png and screenshots/client-B.png
with both clients connected. It sends malformed JSON over a real socket and
separately injects a malformed message event locally to test the UI guard.
The server never sends that simulated malformed event.

## How the connection works

TCP gives an ordered byte stream while connected. After a broken connection, a new TCP stream has no record of messages missed. GET /health is a normal HTTP request with a finite response. For /ws the
browser sends an HTTP/1.1 GET with Upgrade: websocket, Connection: Upgrade,
a random Sec-WebSocket-Key, Origin and protocol version 13. An accepted
upgrade returns 101 Switching Protocols and a matching Sec-WebSocket-Accept.
The library handles handshake verification and frame encoding. Either side
can now send data over the same TCP connection without a new HTTP request.

A WebSocket frame is a transport unit. A message may span multiple frames.
The application reads one complete text message containing one JSON object.
Binary messages are unsupported. WebSocket protocol ping/pong control frames
can be handled below JavaScript. The application ping and pong below are
ordinary JSON messages and exercise the client's event loop. They remain
visible in DevTools. WebSocket version 13 and streamX envelope v1 are independent.

## Envelope v1

protocol.py selects a strict Pydantic model by event type. Duplicate JSON keys, extra fields and coerced types are rejected. Clients send exactly v (integer 1), type (listed below), event_id (canonical
lowercase UUID string) and payload (object with exactly the specified keys).
Each server event gets its own UUID, a UTC server_time in ISO 8601 with
milliseconds, and sender_id. Sender is the affected connection UUID for
membership events, the publishing connection for a message, or the literal
server for ping and error. Server-only fields from clients are rejected.
IDs correlate requests and responses. There is no deduplication or replay.

| Type | Direction | Payload and behavior |
|---|---|---|
| connection.accepted | Server → new client | count and interval_ms, both integers. sender_id is your new connection ID. |
| connection.joined | Server → existing clients | count after registration. |
| connection.left | Server → remaining clients | count after removal, once per connection. |
| message.send | Client → server | text, 1–500 printable characters containing non-whitespace. |
| message.received | Server → all, including author | text and request_id copied from the send event's ID. The echo acknowledges server processing only. |
| heartbeat.ping | Server → one client | Empty object. One outstanding ping per socket. |
| heartbeat.pong | Client → server | ping_id must equal the outstanding ping's UUID. |
| error | Server → offending client only | code string, one of invalid_json, invalid_event, invalid_id, invalid_text, invalid_pong or unsupported_type. Connection remains open within rate limits. |

Example captured during the two-context Chromium test

```json
{"v":1,"type":"message.send","event_id":"fcb03b65-a717-4208-8c98-01d2f40669e5","payload":{"text":"hello streamX"}}
```

```json
{"v":1,"type":"message.received","event_id":"9df60847-4fa8-4adc-bc29-b6d2960eb5d6","sender_id":"f4487f40-a4a7-45a2-a0a5-c622f83758da","server_time":"2026-12-15T18:16:40.411+00:00","payload":{"text":"hello streamX","request_id":"fcb03b65-a717-4208-8c98-01d2f40669e5"}}
```

## Lifecycle and backpressure

Uvicorn runs one process on 127.0.0.1. FastAPI allows one exact Origin
header matching http://127.0.0.1:8040 or http://localhost:8040. Tests use the
actual ephemeral port. Missing, duplicate or foreign origins and excess
connections are refused before acceptance (HTTP 403). Origin helps prevent
another website opening a browser connection. A non-browser client can
supply its own Origin, so this provides no identity or permissions.

An async task yields at an await that needs to wait, letting other connections make progress on the same loop. The hub rejects reused socket objects and duplicate connection IDs. Cleanup checks object identity before removing a peer. The hub reserves admission during upgrade, with at most 16 pending plus
active connections. Each accepted peer runs a reader, single writer and
heartbeat task. Registration and fan-out run without awaiting socket I/O
on one event loop. Broadcast puts the same event in each FIFO immediately.
When a consumer cannot keep up, buffering indefinitely would exhaust memory.
A full 32-event queue or a send taking over two seconds stops that peer.
After any loop ends, the hub removes membership once, cancels and awaits
the sibling tasks and attempts a bounded close. Ctrl+C lets Uvicorn close
connections and drain tasks with a five-second graceful shutdown timeout.

| Close code | Meaning here |
|---|---|
| 1000 | Intentional normal disconnect |
| 1003 | Binary message |
| 1006 | Abnormal loss observed locally, never transmitted as a close code |
| 1008 | More than 10 incoming messages in a rolling second, including pongs and invalid text |
| 1009 | Message larger than 4,096 UTF-8 bytes |
| 1011 | Internal socket failure if a close can still be delivered |
| 1012 | Uvicorn service shutdown |
| 1013 | Queue full or send timeout |
| 4001 | Private application code for heartbeat timeout |

The server checks the previous ping on the next five-second tick. A stale
pong cannot clear another ping. The browser also closes after three intervals
without a ping. Background tab suspension can cause a reconnect.
Unexpected closes trigger up to six attempts. For attempt n starting at 1,
the delay is randomized between half and all of min(8000, 500 × 2^(n−1)) ms.
The counter resets on a successful local pong send or manual connection.
Disconnect cancels pending retries. Each reconnect gets a fresh ID and no
missed events. The page keeps 80 entries per log, uses textContent and stops
sending if the browser already has over 16 KiB buffered.

## Evidence and limits

test_ws.py uses real loopback sockets for network cases, including an abrupt
TCP shutdown. Two isolated unit tests use controlled writer doubles for
overflow, duplicate removal, timeout and failure isolation. check_ws_browser.py
uses two separate Chromium contexts, observes the upgrade with DevTools,
and suppresses one pong on the second socket only. The test server uses
900 ms intervals to accelerate the same code path. See docs/PROGRESS.md.

This is a trusted local learning lab. No TLS, authentication, durable
delivery, cross-process state, global traffic controls or production
recovery. Never send secrets. The fixed HTTP routes serve only the console
assets and health. P0.3 remains separate. HTTP supports independent segment
requests, retries and caching. Small WebSocket events have different timing
and backpressure needs from large media transfers.

## Dependency licenses

Pinned versions are in requirements.txt and browser.txt. No external JS.
MIT covers FastAPI, Pydantic, pydantic-core, annotated-types, annotated-doc,
typing-inspection, AnyIO, h11 and pyee. BSD-3-Clause covers Uvicorn, Starlette,
websockets, idna, Click and Windows-only Colorama. typing-extensions is
PSF-2.0. Playwright is Apache-2.0. greenlet uses MIT and PSF-2.0.
Chromium is a separate browser with its own bundled third-party notices.
