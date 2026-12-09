"""Read-only workbench views over archived experiment evidence."""

import re
import sqlite3
from hashlib import sha256
from pathlib import Path

ASSETS = {
    "/replay": ("replay.html", "text/html"),
    "/assets/replay.js": ("replay.js", "text/javascript"),
    "/assets/replay-model.js": ("replay-model.js", "text/javascript"),
    "/assets/pcm-playback.js": ("pcm-playback.js", "text/javascript"),
    "/assets/replay.css": ("replay.css", "text/css"),
}


def get(handler):
    """Return True only after serving a replay route. The caller checks same-origin access."""
    path = handler.path
    if path in ASSETS:
        name, mime = ASSETS[path]
        handler._send(200, Path(__file__).with_name(name).read_bytes(), mime + "; charset=utf-8")
        return True
    match = re.fullmatch(r"/api/replay/runs/([0-9a-f]{32})/input\.wav", path)
    if not match:
        return False
    from .experiments.config import FIXTURE

    store = handler.server.experiments
    try:
        report = store.get(match[1])
        audio = report and report.get("recording", {}).get("input")
        if not audio:
            handler._send(404, {"error": "此运行没有保存输入录音"})
        else:
            wav = FIXTURE.read_bytes() if audio["id"] == "set-temperature" else store.wav(audio["id"])
            if sha256(wav).hexdigest() != audio.get("sha256_wav"):
                handler._send(409, {"error": "源 WAV 与运行时摘要不一致"})
            else:
                handler._send(200, wav, "audio/wav")
    except (FileNotFoundError, ValueError, KeyError):
        handler._send(404, {"error": "找不到运行时使用的原始 WAV"})
    except (OSError, sqlite3.Error):
        handler._send(503, {"error": "录音存储暂时不可用"})
    return True
