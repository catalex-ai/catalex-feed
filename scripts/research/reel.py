"""Reel transcripts: download a reel, transcribe it on this Mac, keep a few frames, drop the video.

Tools: yt-dlp (brew), ffmpeg (brew), mlx_whisper (uv tool / pip). Cookies come from the
Instagram profile copy, held under the same per-platform lock as scripts/browser/lock.mjs.
"""
import os
import json
import shutil
import subprocess
import time
from pathlib import Path

from . import store

MODEL = "mlx-community/whisper-large-v3-turbo"
MAX_FRAMES = 6
CAPTURE = store.CODE_ROOT / "scripts" / "browser" / "capture.mjs"
TOOLS = ("yt-dlp", "ffmpeg", "mlx_whisper")


class Busy(RuntimeError):
    """Another agent is driving the Instagram profile."""


def _config_dir():
    return Path(os.environ.get("FEED_CONFIG_DIR") or store.ROOT / "credentials")


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False


def _pid(d):
    try:
        return int((Path(d) / "pid").read_text())
    except (OSError, ValueError):
        return None


def _stale(d):
    pid = _pid(d)
    if pid is None:
        try:
            return time.time() - Path(d).stat().st_mtime > 30
        except OSError:
            return True
    return not _alive(pid)


def _acquire(platform):
    """Same protocol as lock.mjs: a pid file in a temp dir, renamed into place."""
    parent = _config_dir() / "locks"
    parent.mkdir(parents=True, exist_ok=True)
    lock = parent / f"{platform}.lock"
    for n in range(3):
        if lock.exists():
            if not _stale(lock):
                return None
            grave = parent / f".stale-{os.getpid()}-{int(time.time() * 1000)}-{n}"
            try:
                os.rename(lock, grave)
            except OSError:
                continue
            if not _stale(grave):  # a live holder slipped in: put it back
                try:
                    if not lock.exists():
                        os.rename(grave, lock)
                except OSError:
                    pass
                return None
            shutil.rmtree(grave, ignore_errors=True)
            continue
        tmp = parent / f".tmp-{os.getpid()}-{int(time.time() * 1000)}-{n}"
        tmp.mkdir()
        (tmp / "pid").write_text(str(os.getpid()))
        try:
            os.rename(tmp, lock)
        except OSError:
            shutil.rmtree(tmp, ignore_errors=True)
            continue
        return lock
    return None


def _release(lock):
    if lock and _pid(lock) == os.getpid():
        shutil.rmtree(lock, ignore_errors=True)


def _wait_lock(platform, wait):
    end = time.time() + wait
    while True:
        lock = _acquire(platform)
        if lock or time.time() >= end:
            return lock
        time.sleep(2)


def _ytdlp(url, mp4, run, wait):
    """Public reels download without cookies. Only then try the signed-in Instagram profile
    copy, under its lock. Reading its cookies asks the macOS keychain, which can raise a
    prompt, so a run with no person in it skips that step."""
    base = ["yt-dlp", "-f", "mp4/best", "--no-playlist", "--quiet", "--no-warnings",
            "--socket-timeout", "30", "-o", str(mp4)]
    r = run(base + [url], capture_output=True, text=True, timeout=300)
    if r.returncode == 0 and mp4.is_file():
        return True
    if os.environ.get("FEED_UNATTENDED") == "1":
        return False
    profile = _config_dir() / "research-browser-instagram"
    lock = _wait_lock("instagram", wait)
    if not lock:
        raise Busy("instagram is busy (another agent holds its lock)")
    try:
        r = run(base[:1] + ["--cookies-from-browser", f"chrome:{profile}"] + base[1:] + [url],
                capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return False
    finally:
        _release(lock)
    return r.returncode == 0 and mp4.is_file()


def _captured_src(url, day, root, run):
    """The <video> src that capture.mjs saw on the reel page (it takes the lock itself)."""
    env = {**os.environ, "FEED_DATA": str(store._root(root))}
    r = run(["node", str(CAPTURE), "item", "instagram", url, "--day", day],
            capture_output=True, text=True, timeout=600, env=env)
    for line in reversed((r.stdout or "").splitlines()):
        try:
            src = json.loads(line).get("video_src")
        except (ValueError, AttributeError):
            continue
        if isinstance(src, str) and src.startswith(("https://", "http://")):
            return src
    return None


def transcribe(day: str, item_id: str, url: str, root: Path = None, run=subprocess.run,
               wait: int = 600) -> dict:
    reels = store.day_dir(day, root) / "reels"
    mp4, wav = reels / f"{item_id}.mp4", reels / f"{item_id}.wav"
    txt = reels / f"{item_id}.txt"
    try:
        if not _ytdlp(url, mp4, run, wait):
            src = _captured_src(url, day, root, run)
            if not src:
                raise RuntimeError("could not download the reel (yt-dlp failed and no video src was captured)")
            run(["curl", "-sSfL", "--max-time", "300", "-o", str(mp4), src],
                capture_output=True, text=True, timeout=320)
            if not mp4.is_file():
                raise RuntimeError("could not download the captured video src")
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-vn", "-ar", "16000", "-ac", "1", str(wav)],
            capture_output=True, text=True, timeout=300, check=False)
        if not wav.is_file():
            raise RuntimeError("ffmpeg could not pull the audio")
        run(["mlx_whisper", str(wav), "--model", MODEL, "--output-format", "txt",
             "--output-dir", str(reels), "--output-name", item_id, "--verbose", "False"],
            capture_output=True, text=True, timeout=1200, check=False)
        if not txt.is_file():
            raise RuntimeError("mlx_whisper wrote no transcript")
        transcript = " ".join(txt.read_text().split())
        for old in reels.glob(f"{item_id}-f*.jpg"):
            old.unlink()
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-vf", "fps=1/4",
             "-frames:v", str(MAX_FRAMES), "-q:v", "3", str(reels / f"{item_id}-f%d.jpg")],
            capture_output=True, text=True, timeout=300, check=False)
        frames = sorted((str(p) for p in reels.glob(f"{item_id}-f*.jpg")),
                        key=lambda p: int(Path(p).stem.rsplit("-f", 1)[1]))
    finally:
        for p in (mp4, wav, txt):
            p.unlink(missing_ok=True)
    store.add_items(day, [{"url": url, "transcript": transcript}], root=root)
    return {"transcript": transcript, "frames": frames}


def missing_tools():
    return [t for t in TOOLS if not shutil.which(t)]
