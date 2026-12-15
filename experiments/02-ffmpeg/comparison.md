# Synthetic MP4 comparison

Linux x86_64, Python 3.12.14

ffmpeg version 7.1.5-0+deb13u1 Copyright (c) 2000-2026 the FFmpeg developers
ffprobe version 7.1.5-0+deb13u1 Copyright (c) 2007-2026 the FFmpeg developers

All files passed full audio and video decoding. Rates use decimal kb/s.
Time covers generation or transcoding only. Ratio = source bytes / file bytes.

| File | Pixels | Bytes | Video kb/s | Total kb/s | Wall s | Ratio |
|---|---|---:|---:|---:|---:|---:|
| source | 1920×1080 | 20609942 | 27377.3 | 27479.9 | 0.653 | 1.0 |
| 1080p-crf23 | 1920×1080 | 3785499 | 4943.6 | 5047.3 | 1.279 | 5.44 |
| 720p-crf23 | 1280×720 | 1084356 | 1341.8 | 1445.8 | 0.634 | 19.01 |
| 480p-crf23 | 854×480 | 458945 | 507.9 | 611.9 | 0.449 | 44.91 |
| 720p-crf18 | 1280×720 | 2152091 | 2765.4 | 2869.5 | 0.857 | 9.58 |
| 720p-crf30 | 1280×720 | 448106 | 493.5 | 597.5 | 0.92 | 45.99 |
| 720p-800k | 1280×720 | 676262 | 797.7 | 901.7 | 0.6 | 30.48 |
| 720p-2400k | 1280×720 | 1887132 | 2412.2 | 2516.2 | 0.706 | 10.92 |

## Stream checks

| File | Video / audio | Duration s | FPS | Frames | Keyframes (s) | GOP frames |
|---|---|---:|---:|---:|---|---|
| source | h264 / aac | 6.0 | 24.0 | 144 | [0.0, 2.0, 4.0] | [48, 48, 48] |
| 1080p-crf23 | h264 / aac | 6.0 | 24.0 | 144 | [0.0, 2.0, 4.0] | [48, 48, 48] |
| 720p-crf23 | h264 / aac | 6.0 | 24.0 | 144 | [0.0, 2.0, 4.0] | [48, 48, 48] |
| 480p-crf23 | h264 / aac | 6.0 | 24.0 | 144 | [0.0, 2.0, 4.0] | [48, 48, 48] |
| 720p-crf18 | h264 / aac | 6.0 | 24.0 | 144 | [0.0, 2.0, 4.0] | [48, 48, 48] |
| 720p-crf30 | h264 / aac | 6.0 | 24.0 | 144 | [0.0, 2.0, 4.0] | [48, 48, 48] |
| 720p-800k | h264 / aac | 6.0 | 24.0 | 144 | [0.0, 2.0, 4.0] | [48, 48, 48] |
| 720p-2400k | h264 / aac | 6.0 | 24.0 | 144 | [0.0, 2.0, 4.0] | [48, 48, 48] |
