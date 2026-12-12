"""Turn an ad's image or video into image blocks the model can look at.

Images are scaled down to 768 px on the long side. Videos become single frames at
the requested timestamps (default: one per second), each labelled with its time so
the model can cite an exact moment. ffmpeg does the decoding; results are cached in
.cache/media at the repository root, so a rerun does not decode again.
"""
from __future__ import annotations

import base64
import hashlib
import subprocess
from pathlib import Path

# Kept at the repository root, outside code/, so frames cut from the dataset never land in code.zip.
CACHE = Path(__file__).resolve().parents[2] / ".cache" / "media"
MAX_FRAMES = 16
IMAGE_LONG_SIDE = 768  # px; enough to read on-image text
FRAME_HEIGHT = 360  # px; the source videos are 360 px tall


def _ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True, timeout=60)


def duration_s(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, timeout=30, check=True)
    return float(out.stdout.strip())


def _cached(path: Path, tag: str) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{path}|{path.stat().st_mtime}|{tag}".encode()).hexdigest()[:16]
    return CACHE / f"{key}.jpg"


def _block(jpg: Path) -> dict:
    data = base64.standard_b64encode(jpg.read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def image_blocks(path: Path) -> list[dict]:
    out = _cached(path, f"img{IMAGE_LONG_SIDE}")
    if not out.exists():
        _ffmpeg(["-i", str(path), "-vf", f"scale='if(gt(iw,ih),{IMAGE_LONG_SIDE},-2)':'if(gt(iw,ih),-2,{IMAGE_LONG_SIDE})'", "-q:v", "4", str(out)])
    return [_block(out)]


def video_blocks(path: Path, times: list[float] | None = None) -> list[dict]:
    """Labelled frames at the given seconds (clamped to the clip), at most MAX_FRAMES."""
    length = duration_s(path)
    if not times:
        times = [float(t) for t in range(0, int(length) + 1)]
    times = sorted({round(min(max(t, 0.0), max(length - 0.05, 0.0)), 2) for t in times})
    if len(times) > MAX_FRAMES:
        step = len(times) / MAX_FRAMES
        times = [times[int(i * step)] for i in range(MAX_FRAMES)]
    blocks: list[dict] = [{"type": "text", "text": f"Video {path.name}: {length:.2f}s long. Frames follow."}]
    for t in times:
        out = _cached(path, f"t{t}")
        if not out.exists():
            _ffmpeg(["-ss", f"{t}", "-i", str(path), "-frames:v", "1", "-vf", f"scale=-2:{FRAME_HEIGHT}", "-q:v", "4", str(out)])
        blocks += [{"type": "text", "text": f"t = {t:.2f}s ({int(t // 60):02d}:{t % 60:05.2f})"}, _block(out)]
    return blocks


def creative_blocks(path: Path, times: list[float] | None = None) -> list[dict]:
    if path.suffix.lower() in {".mp4", ".mov", ".webm"}:
        return video_blocks(path, times)
    return image_blocks(path)
