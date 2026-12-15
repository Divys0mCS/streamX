# P0.1 · Progressive MP4

Use Python 3.12 and FFmpeg with the lavfi testsrc2 source and libx264 encoder.
The server and HTTP tests use only the Python standard library. No account is needed.

## Run from the repository root

POSIX shell

```sh
cd experiments/01-http-video
ffmpeg -v error -nostdin -n -f lavfi -i testsrc2=size=320x180:rate=24 -t 10 -c:v libx264 -threads 2 -pix_fmt yuv420p -movflags +faststart clip.mp4
python3 -m unittest -v
python3 server.py
```

Windows PowerShell

```powershell
Set-Location experiments/01-http-video
ffmpeg -v error -nostdin -n -f lavfi -i testsrc2=size=320x180:rate=24 -t 10 -c:v libx264 -threads 2 -pix_fmt yuv420p -movflags +faststart clip.mp4
py -3.12 -m unittest -v
py -3.12 server.py
```

Open `http://127.0.0.1:8000/` on the server machine. Stop with Ctrl+C.
The clip is silent by design. FFmpeg's -n protects an existing file. Reuse the
fixture or move it aside before regenerating. For a missing encoder check
`ffmpeg -encoders` for libx264. A 404 on the video means to check the lab
directory for clip.mp4. An empty or oversized file returns 500. If the port is
busy, check for another running copy. For decode errors use an H.264-capable browser.

## Follow the bytes

The browser loads / and its native video element requests /clip.mp4. Faststart
puts the MP4 index near the beginning so the browser can locate samples early.
The browser buffers upcoming media while decoding. A seek outside buffered
data can trigger a request starting near a keyframe from which decoding can
resume. The browser maps times to offsets. The server only sees byte positions.

For a file of N bytes, all successful media responses advertise video/mp4
and Accept-Ranges: bytes. Try these from a second terminal (use curl.exe and replace `/dev/null` with `NUL` in PowerShell).

```sh
curl -I http://127.0.0.1:8000/clip.mp4
curl -s -D - -o /dev/null http://127.0.0.1:8000/clip.mp4
curl -s -D - -o /dev/null -r 8-31 http://127.0.0.1:8000/clip.mp4
curl -i -r 9999999- http://127.0.0.1:8000/clip.mp4
```

| Request | Status | Content-Length | Content-Range |
|---|---|---|---|
| HEAD (Range ignored) | 200, no body | N | absent |
| GET | 200 | N | absent |
| GET bytes=8-31 | 206 | 24 | bytes 8-31/N |
| GET beyond EOF | 416 | 0 | bytes */N |

Both endpoints of a range count. Open-ended and suffix ranges work too.
The lab rejects malformed, repeated and multipart byte ranges with 416.
It serves two fixed files, rejects symlinks, limits each file to 4 MiB,
limits offsets to 20 digits and uses a five-second socket idle timeout.
It reads the small file into memory per request, even for HEAD. Keep this
threaded development server local. It has no authentication or global load controls.

## Observe playback

Open DevTools → Network, filter for clip.mp4 and reload. Play, pause, seek
to 7 seconds, back to 2 and resume. Compare Range and Content-Range. Try
throttling to see whether playback starts before download finishes. A cached
or buffered seek can require zero new requests. See the [run record](../../docs/PROGRESS.md).

Optional automation from this directory with the server running uses Python
Playwright 1.62.0 and installed Chromium on PATH (or Playwright's matching
browser if already installed). Run `python3 check_browser.py` or
`py -3.12 check_browser.py`. The script drives the media API. Check native
controls and keyboard focus manually.
