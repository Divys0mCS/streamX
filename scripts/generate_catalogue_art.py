"""Generate original fictional landscape artwork with FFmpeg and Pillow-free PPM."""

import math
import random
import re
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
seed = (root / "apps/web/src/lib/catalogue.ts").read_text()
out = root / "apps/web/public/art"
out.mkdir(parents=True, exist_ok=True)
palettes = [
    (15, 119, 139),
    (197, 44, 52),
    (194, 125, 59),
    (116, 60, 150),
    (42, 137, 191),
    (220, 83, 38),
    (95, 140, 102),
]
width, height = 900, 520
for index, title in enumerate(re.findall(r"^ \['([^']+)'", seed, re.M)):
    name = title.lower().replace(" ", "-")
    rng = random.Random(index)
    tint = palettes[index % len(palettes)]
    sun_x = width * (0.55 + 0.24 * rng.random())
    sun_y = height * (0.28 + 0.13 * rng.random())
    radius = 45 + rng.randrange(65)
    skyline = [
        height * (0.64 + 0.068 * math.sin(x / 54 + index) + 0.039 * math.sin(x / 17))
        for x in range(width)
    ]
    buildings = [
        rng.randrange(8, 102) if rng.random() > 0.4 else 0
        for _ in range(width // 15 + 1)
    ]
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            dist = math.hypot(x - sun_x, y - sun_y)
            glow = max(0, 1 - dist / 430)
            sun = dist < radius
            ground = y > skyline[x]
            building = index % 3 == 1 and y > skyline[x] - buildings[x // 15]
            grain = rng.randrange(8)
            window = building and x % 15 in (3, 4, 9) and y % 12 in (2, 3)
            for c in tint:
                value = 7 + grain + c * (0.1 + 0.67 * glow) + (0.08 * c * y / height)
                if ground or building:
                    value = 9 + grain + c * 0.09
                if sun and not (building or ground):
                    value = c * 0.32 + 143 + grain
                if window:
                    value += 61
                if ground and abs(x - sun_x) < (y - sun_y) * 0.63 and y % 9 == 0:
                    value += 0.19 * c * glow
                pixels.append(min(255, int(value)))
    data = f"P6\n{width} {height}\n255\n".encode() + pixels
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "ppm_pipe",
            "-i",
            "pipe:0",
            "-frames:v",
            "1",
            "-q:v",
            "4",
            str(out / (name + ".jpg")),
        ],
        input=data,
        check=True,
        timeout=20,
    )
