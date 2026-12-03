#!/usr/bin/env python3
# ============================================================
# EX DOWNLOADER — local API server
# Same yt-dlp engine as the original tkinter app. It serves the
# HTML UI and the /api/* endpoints used by app.py (native
# desktop window) or by a browser in standalone mode.
#
# Requires: pip install yt-dlp   (ffmpeg needed for MP3 + merge)
# ============================================================

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import yt_dlp
except ImportError:
    sys.exit("yt-dlp is required. Install it with:  pip install yt-dlp")

def resource_dir():
    """Folder holding index.html / icon.ico — works both as a script and
    inside a PyInstaller one-file exe (files unpack to sys._MEIPASS)."""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


INDEX_PATH = os.path.join(resource_dir(), "index.html")
ICON_PATH = os.path.join(resource_dir(), "icon.ico")
DEFAULT_DIR = os.path.join(os.path.expanduser("~"), "Downloads")

QUALITIES = ("Best", "1080p", "720p", "480p", "360p")
BITRATES = (128, 192, 320)

_lock = threading.Lock()
job = {"state": "idle"}


def job_public():
    with _lock:
        return dict(job)


def set_job(**kw):
    with _lock:
        job.update(kw)


def fmt_speed(speed):
    if not speed:
        return ""
    if speed >= 1024 * 1024:
        return f"{speed / (1024 * 1024):.2f} MB/s"
    return f"{speed / 1024:.1f} KB/s"


def fmt_size(size):
    if not size:
        return ""
    if size >= 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024 * 1024):.2f} GB"
    return f"{size / (1024 * 1024):.1f} MB"


# ----------------------- download engine -----------------------

def start_download(url, kind, quality, folder, bitrate, proxy=""):
    with _lock:
        if job.get("state") in ("running", "finalizing"):
            return False, "A download is already in progress. Please wait for it to finish."
        job.clear()
        job.update({
            "state": "running", "pct": 0.0, "speed": "", "eta": None,
            "title": "", "message": "", "filename": None, "size": "",
            "folder": folder, "kind": kind, "quality": quality,
        })
    threading.Thread(
        target=_download_worker,
        args=(url, kind, quality, folder, bitrate, proxy),
        daemon=True,
    ).start()
    return True, ""


def _network_error(msg):
    """Detect proxy/network level failures (SSL errors, dead proxy, DNS…)."""
    keys = (
        "wrong_version_number", "ssl", "proxy", "connection reset",
        "connection refused", "timed out", "temporary failure",
        "unreachable", "getaddrinfo failed", "unable to download",
    )
    low = (msg or "").lower()
    return any(k in low for k in keys)


def _friendly_error(msg):
    """Translate raw yt-dlp/stack errors into short, actionable messages."""
    low = (msg or "").lower()
    if "wrong_version_number" in low or "ssl" in low or "proxy" in low \
            or "unable to download" in low:
        return ("Network/SSL error — YouTube is not reachable through the current "
                "proxy/VPN (it was also retried without a proxy). If your VPN has a "
                "TUN/system mode, turn it on, or enter a working proxy such as "
                "socks5://127.0.0.1:10808 in the Proxy field.")
    if "sign in to confirm" in low:
        return "YouTube asked for sign-in (bot check). Try again later or use another proxy/IP."
    if "unavailable" in low:
        return "This video is unavailable."
    if "private video" in low:
        return "This video is private."
    if "ffmpeg" in low:
        return "ffmpeg is missing — install it and try again."
    return (msg or "Download failed.")[:200]


def _probe_codecs(path):
    """Return (video_codec, audio_codec) using ffprobe, or (None, None)."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None, None
    out = {}
    for stream in ("v:0", "a:0"):
        try:
            r = subprocess.run(
                [ffprobe, "-v", "error", "-select_streams", stream,
                 "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
                capture_output=True, text=True, timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out[stream] = r.stdout.strip().splitlines()[0] if r.stdout.strip() else None
        except Exception:
            out[stream] = None
    return out["v:0"], out["a:0"]


def _ensure_compatible(path):
    """Make sure the mp4 is H.264 + AAC; re-encode only what is needed."""
    vcodec, acodec = _probe_codecs(path)
    if vcodec is None:  # ffprobe unavailable / unreadable: leave file as is
        return path
    v_ok = vcodec == "h264"
    a_ok = acodec in (None, "aac", "mp3")
    if v_ok and a_ok:
        return path

    set_job(state="finalizing", pct=99.5,
            message="Converting to H.264/AAC for compatibility…")
    tmp = os.path.splitext(path)[0] + ".compat.mp4"
    cmd = ["ffmpeg", "-y", "-i", path, "-map", "0:v:0", "-map", "0:a?"]
    cmd += ["-c:v", "copy"] if v_ok else [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    cmd += ["-c:a", "copy"] if a_ok else ["-c:a", "aac", "-b:a", "192k"]
    cmd += ["-movflags", "+faststart", tmp]
    r = subprocess.run(
        cmd, capture_output=True, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if r.returncode != 0 or not os.path.isfile(tmp):
        if os.path.isfile(tmp):
            os.remove(tmp)
        raise RuntimeError((r.stderr or "ffmpeg failed").strip().splitlines()[-1])
    os.replace(tmp, path)
    return path


def _download_worker(url, kind, quality, folder, bitrate, proxy=""):
    try:
        os.makedirs(folder, exist_ok=True)
    except Exception as exc:
        set_job(state="error", message=f"Cannot use the save folder: {exc}")
        return

    if shutil.which("ffmpeg") is None:
        set_job(
            state="error",
            message="ffmpeg was not found on PATH. It is required for MP3 audio and for "
                    "merging high-quality video. Install ffmpeg and try again.",
        )
        return

    options = {
        "outtmpl": os.path.join(folder, "%(title)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
        "overwrites": False,
    }

    if kind == "Audio":
        options.update({
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": str(bitrate),
            }],
        })
    else:
        # Prefer H.264 (avc1) video + AAC (m4a) audio: these play everywhere
        # (Windows Movies & TV, phones, TVs). The default "bestvideo" is usually
        # VP9/AV1 + Opus, which many players report as "codec not supported".
        hf = "" if quality == "Best" else f"[height<={quality.removesuffix('p')}]"
        fmt = (
            f"bestvideo[vcodec^=avc1]{hf}+bestaudio[ext=m4a]/"
            f"bestvideo[vcodec^=avc1]{hf}+bestaudio/"
            f"best[ext=mp4]{hf}/"
            f"bestvideo{hf}+bestaudio/best{hf}"
        )
        options.update({
            "format": fmt,
            "merge_output_format": "mp4",
        })

    # Cumulative progress across the separate video/audio streams, so the bar
    # climbs monotonically instead of jumping back to 0 for the second stream.
    track = {"last_file": None, "done_bytes": 0, "last_total": 0, "last_ui": 0.0}

    def hook(data):
        status = data.get("status")
        if status == "downloading":
            fname = data.get("filename")
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            downloaded = data.get("downloaded_bytes", 0)
            if fname != track["last_file"]:
                track["done_bytes"] += track["last_total"]
                track["last_total"] = 0
                track["last_file"] = fname
            if total > track["last_total"]:
                track["last_total"] = total
            denom = track["done_bytes"] + (total or track["last_total"] or downloaded)
            pct = (track["done_bytes"] + downloaded) / denom * 100 if denom else 0.0
            now = time.time()
            if now - track["last_ui"] >= 0.25:  # throttle UI writes
                track["last_ui"] = now
                stream = "audio" if kind == "Audio" else (
                    "video" if track["done_bytes"] == 0 else "audio"
                )
                set_job(
                    pct=round(min(pct, 99.5), 1),
                    speed=fmt_speed(data.get("speed")),
                    eta=data.get("eta"),
                    message=f"Downloading {stream} stream…",
                )
        elif status == "finished":
            track["done_bytes"] += track["last_total"]
            track["last_total"] = 0
            set_job(
                state="finalizing",
                message="Converting to MP3…" if kind == "Audio" else "Merging / converting…",
            )

    # Register the hook with yt-dlp, otherwise it never runs and the UI bar
    # sits at 0% until the job finishes and jumps straight to 100%.
    options["progress_hooks"] = [hook]

    # Proxy strategy: try the configured proxy first (user-set, or the system
    # default), then fall back to a DIRECT connection. A stale or wrongly
    # configured system proxy (e.g. an HTTP port speaking TLS) commonly causes
    # SSL errors such as WRONG_VERSION_NUMBER.
    attempts = ([proxy] if proxy else [None]) + [""]
    last_error = "Download failed."
    final_path = None
    info = None

    for i, attempt in enumerate(attempts):
        opts = dict(options)
        if attempt is not None:
            opts["proxy"] = attempt  # "" = direct connection, no proxy
        if attempt == "" and i > 0:
            set_job(state="running", message="Retrying without proxy…")
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)

                # A playlist link with noplaylist may still return a wrapper.
                candidates = [info]
                entries = info.get("entries")
                if entries:
                    candidates += list(entries)

                final_path = None
                for cand in candidates:
                    if not cand:
                        continue
                    reqs = cand.get("requested_downloads") or []
                    if reqs and reqs[0].get("filepath"):
                        final_path = reqs[0]["filepath"]
                        info = cand
                        break
                if not final_path:
                    final_path = ydl.prepare_filename(info)
                    if kind == "Audio":
                        final_path = os.path.splitext(final_path)[0] + ".mp3"

            if not final_path or not os.path.isfile(final_path):
                raise RuntimeError("Download finished but the output file was not found.")
            break  # success
        except Exception as exc:
            last_error = str(exc) or "Download failed."
            final_path = None
            if i == len(attempts) - 1 or not _network_error(last_error):
                break
            set_job(state="running", pct=0.0, message="Network error — retrying without proxy…")

    if not final_path or not os.path.isfile(final_path):
        set_job(state="error", message=_friendly_error(last_error), speed="", eta=None)
        return

    # Safety net: if YouTube only offered VP9/AV1/Opus, convert to H.264 + AAC
    # so the file plays in any player.
    if kind != "Audio":
        try:
            final_path = _ensure_compatible(final_path)
        except Exception as exc:
            set_job(state="error", message=f"Compatibility conversion failed: {str(exc)[:150]}",
                    speed="", eta=None)
            return

    set_job(
        state="done", pct=100.0, speed="", eta=None, message="",
        filename=os.path.basename(final_path),
        size=fmt_size(os.path.getsize(final_path)),
        folder=folder,
        title=info.get("title") if info else "",
    )


# ----------------------- local HTTP API -----------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "EXDownloader/1.0"

    def log_message(self, *args):
        pass  # keep the console quiet

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            try:
                with open(INDEX_PATH, "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            except OSError:
                return self._send(500, {"error": "index.html not found next to server.py"})
        if self.path in ("/favicon.ico", "/icon.ico"):
            try:
                with open(ICON_PATH, "rb") as f:
                    return self._send(200, f.read(), "image/x-icon")
            except OSError:
                return self._send(404, {"error": "icon.ico not found"})
        if self.path == "/api/health":
            return self._send(200, {
                "backend": True,
                "job": job_public(),
                "default_dir": DEFAULT_DIR,
            })
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return self._send(400, {"error": "Invalid JSON body."})

        if self.path == "/api/download":
            url = str(payload.get("url") or "").strip()
            kind = "Audio" if payload.get("kind") == "Audio" else "Video"
            quality = payload.get("quality") if payload.get("quality") in QUALITIES else "Best"
            try:
                bitrate = int(payload.get("bitrate") or 192)
            except (TypeError, ValueError):
                bitrate = 192
            if bitrate not in BITRATES:
                bitrate = 192
            folder = str(payload.get("folder") or "").strip() or DEFAULT_DIR
            proxy = str(payload.get("proxy") or "").strip()
            if proxy and "://" not in proxy:
                proxy = "http://" + proxy  # bare host:port from the user

            if not url:
                return self._send(400, {"error": "Please paste a YouTube URL."})
            if not re.match(r"^https?://", url, re.I):
                return self._send(400, {"error": "Please enter a valid URL starting with http(s)://"})

            ok, err = start_download(url, kind, quality, folder, bitrate, proxy)
            if not ok:
                return self._send(409, {"error": err})
            return self._send(200, {"ok": True, "job": job_public()})

        if self.path == "/api/open":
            folder = str(payload.get("folder") or "").strip() or DEFAULT_DIR
            if not os.path.isdir(folder):
                return self._send(400, {"error": "That folder does not exist."})
            try:
                if sys.platform.startswith("win"):
                    os.startfile(folder)  # noqa: S606 - local, user-requested
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", folder])
                else:
                    subprocess.Popen(["xdg-open", folder])
                return self._send(200, {"ok": True})
            except Exception as exc:
                return self._send(500, {"error": f"Could not open the folder: {exc}"})

        return self._send(404, {"error": "not found"})


def start_server():
    """Bind 127.0.0.1 on the preferred port (or the next free one)."""
    for port in (8765, 8766, 8767, 0):
        try:
            return ThreadingHTTPServer(("127.0.0.1", port), Handler)
        except OSError:
            continue
    return None


def main():
    server = start_server()
    if server is None:
        sys.exit("Could not bind a local port.")

    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"EX DOWNLOADER running at {url}   (Ctrl+C to stop)")
    print(f"Default save folder: {DEFAULT_DIR}")

    def open_browser():
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=open_browser, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
