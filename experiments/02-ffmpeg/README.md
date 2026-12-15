# P0.2 · From test pattern to measured MP4s

Start with [the measured table](comparison.md) or inspect [the numeric results](comparison.json).
MP4 is the container. It stores timed tracks, indexes and metadata. H.264
compresses the pictures and AAC encodes the sound. FFprobe reads the container
and frames. FFmpeg generates, encodes and decodes them.

## Reproduce from the repository root

Use Python 3.12 and a trusted FFmpeg distribution containing ffprobe,
libx264, aac and lavfi on PATH. No Python packages required. Run the lab
before the tests, which use its actual files. Reserve the filenames in the
table for generated MP4s. Each run replaces those files and both comparison
reports after all media passes. Allow about 100 MiB free for a rerun.
Run one instance at a time.

Linux

```sh
cd experiments/02-ffmpeg
python3 --version
ffmpeg -version
ffprobe -version
ffmpeg -hide_banner -encoders | grep -E 'libx264 | aac '
python3 lab.py
python3 -m unittest -v
python3 -c "from pathlib import Path; from media import inspect_media; print(inspect_media(Path('source.mp4')))"
```

Windows PowerShell

```powershell
Set-Location experiments/02-ffmpeg
py -3.12 --version
ffmpeg -version
ffprobe -version
ffmpeg -hide_banner -encoders | Select-String 'libx264 | aac '
py -3.12 lab.py
py -3.12 -m unittest -v
py -3.12 -c "from pathlib import Path; from media import inspect_media; print(inspect_media(Path('source.mp4')))"
```

To see raw source metadata in either shell run
`ffprobe -v error -show_format -show_streams -of json source.mp4`.
For the complete frame analysis use the Python inspector above.
If an encoder is missing, check which build is on PATH. If a command times out,
check CPU load and disk space before retrying. A failed run can leave the prior
reports in place. Check the exit status before interpreting results.

## Reuse the utilities

Run this Python example in the lab directory with a fresh output filename.
Use only short, trusted local MP4s matching this lab's source contract.

```python
from pathlib import Path
from media import command, transcode, validate

source, output = Path("source.mp4"), Path("example.mp4")
print(command(source, output, 720, crf=23))
transcode(source, output, 720, crf=23)
print(validate(output, 720))
```

Use exactly one of crf or kbps. The lab uses argument arrays without a shell,
absolute file paths, a local input protocol allowlist, a 64 MiB input ceiling
and a 90-second timeout per process. Encodes run sequentially. Temporary
directories clean up partial encodes. These controls suit trusted fixtures.
Frame JSON is collected in memory and there is no OS-level sandbox for uploads.

## Reading the commands in media.py

| Option | Engineering purpose |
|---|---|
| -version, -hide_banner, -encoders | Identify the build, suppress the banner and list available encoders during setup. |
| -v error, -nostdin, -n | Report errors, avoid interactive prompts and refuse overwrites by FFmpeg. The Python runner uses fresh temporary paths. |
| -filter_threads 2, -threads 2, -threads:v 2 | Limit filter, input decoder and output video encoder parallelism respectively. These are per-component settings. |
| -f lavfi, -i testsrc2=size=1920x1080:rate=24 | Select a generated input and produce a moving 1080p pattern at 24 frames/s. |
| -f lavfi, -i sine=frequency=440:sample_rate=48000 | Generate a mono 440 Hz reference tone at 48,000 samples/s. |
| -t 6 | Stop after six seconds of output. |
| -c:v libx264, -pix_fmt yuv420p | Encode H.264 using 8-bit planar 4:2:0. Each 2×2 luma block shares one sample of each chroma channel. |
| -g 48, -sc_threshold 0 | Limit keyframe spacing to 48 frames and disable extra scene-cut keyframes. Verify the actual spacing with FFprobe. |
| -preset ultrafast, -crf 0 | Generate a fast, lossless x264 reference for the supplied YUV frames. The AAC audio is lossy. |
| -c:a aac, -b:a 96k | Encode the tone once with a target of 96 kb/s. |
| -protocol_whitelist file, -f mov, -i PATH | Read only local files through the MOV/MP4 demuxer. |
| -map 0:v:0, -map 0:a:0 | Require the first video and first audio stream from input zero. |
| -vf scale=W:H,setsar=1 | Resize and use square pixels. 854×480 approximates 16:9 with an even width for 4:2:0. |
| -preset veryfast | Keep x264's speed versus compression effort fixed across variants. |
| -crf 18/23/30 | Constant rate factor. Lower values generally retain more detail and spend more bits. File size varies with content. |
| -b:v 800k or 2400k | Single-pass average video bitrate target. Instantaneous and final average rates can vary. |
| -c:a copy | Remux the source AAC packets without another lossy encode. |
| -movflags +faststart, .mp4 suffix | Select MP4 by extension and move its index to the front for progressive playback. |
| -show_format, -show_streams, -of json | Return machine-readable container and track metadata. |
| -show_frames, -show_entries frame=media_type,key_frame,best_effort_timestamp_time | Identify video frames, keyframe flags and presentation times in seconds. |
| -xerror, -f null - | Stop on decoding errors and discard decoded output. Both tracks are decoded through EOF. |

## Interpret the experiment

Each variant starts from the same reference. Compare the three CRF 23 files
to isolate resolution, then compare 720p CRF settings or the two 720p bitrate
targets separately. Total bitrate includes audio and container overhead.
Divide source bytes by output bytes to get the reported compression ratio.
This baseline is a compressed lossless video with AAC, not raw RGB.

A group of pictures (GOP) starts at a keyframe in this lab. The inspector
counts frames until the next keyframe or EOF. With 24 fps, a 48-frame GOP
lasts two seconds. To seek to 3 seconds a player can decode from the keyframe
at 2 seconds. This explains why P0.1 byte requests need not start exactly
at the desired presentation time.

The JSON field seconds is elapsed wall time around one FFmpeg call, including
startup and writing. duration is media time. Other fields include track
durations, bitrates in bits/s, frame indices starting at zero and keyframe
timestamps. Single-run times vary with machine load and encoder build.
A successful decode demonstrates readable streams. No PSNR, SSIM, VMAF
or subjective ratings were measured. For a separate visual exercise, pause
the 720p CRF 18 and 30 files at the same time and compare moving edges.
