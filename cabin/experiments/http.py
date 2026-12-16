"""Same-origin routes called by the existing loopback panel handler."""

import re
import sqlite3

from ..tasks.schema import object_fields, parse
from ..users.runtime import MAX_REQUEST_BYTES
from ..web import asset
from .archive import MAX_ARCHIVE, verify_archive
from .config import MAX_WAV_BYTES, catalog, register_wav
from .service import run_matrix
from .suites import create_suite, download_suite, read_suite, run_unit

ASSETS = {"/experiments": ("experiments.html", "text/html"),
          "/assets/experiments.js": ("experiments.js", "text/javascript"),
          "/assets/suites.js": ("suites.js", "text/javascript"),
          "/assets/experiments.css": ("experiments.css", "text/css")}


def get(handler):
    path = handler.path
    store = handler.server.experiments
    try:
        if path in ASSETS:
            name, mime = ASSETS[path]
            return handler._send(200, asset(name),
                                 mime + "; charset=utf-8")
        if path == "/api/experiments/catalog":
            return handler._send(200, catalog(store, handler.server.providers))
        if path == "/api/experiments/runs":
            return handler._send(200, {"runs": store.recent()})
        if path == "/api/experiments/suites":
            return handler._send(200, {"suites": store.recent_suites()})
        suite = re.fullmatch(r"/api/experiments/suites/([a-f0-9]{32})(/archive\.zip)?", path)
        if suite:
            result = read_suite(suite[1], store)
            if result and suite[2]:
                return handler._send(200, download_suite(result, store), "application/zip")
            if result:
                return handler._send(200, result)
        match = re.fullmatch(r"/api/experiments/runs/([a-f0-9]{32})", path)
        if match:
            report = store.get(match[1])
            if report:
                return handler._send(200, report)
        return handler._send(404, {"error": "找不到该实验资源"})
    except (OSError, sqlite3.Error):
        return handler._send(503, {"error": "本机实验文件或数据库暂时不可用"})


def post(handler):
    upload = handler.path == "/api/experiments/recordings"
    suite = handler.path == "/api/experiments/suites"
    verify = handler.path == "/api/experiments/suites/verify"
    unit = re.fullmatch(r"/api/experiments/suites/([a-f0-9]{32})/units", handler.path)
    if not (upload or suite or unit or verify) and handler.path != "/api/experiments/runs":
        return handler._send(404, {"error": "实验接口不存在"})
    types = ("application/zip",) if verify else ("audio/wav", "audio/x-wav") if upload else ("application/json",)
    if handler.headers.get_content_type() not in types:
        return handler._send(415, {"error": "需要 " + " / ".join(types)})
    try:
        length = int(handler.headers.get("Content-Length", ""))
        limit = MAX_ARCHIVE if verify else MAX_WAV_BYTES if upload else MAX_REQUEST_BYTES
        if not 0 < length <= limit:
            return handler._send(413, {"error": f"请求长度须在 1–{limit} 字节内"})
        data = handler.rfile.read(length)
        if len(data) != length:
            raise ValueError("请求数据不完整")
        if verify:
            return handler._send(200, verify_archive(data))
        store = handler.server.experiments
        if upload:
            return handler._send(200, register_wav(store, data))
        payload = parse(data, limit)
        if suite:
            result = create_suite(payload, store)
        elif unit:
            object_fields(payload, ("index",), "执行批跑")
            result = run_unit(unit[1], payload["index"], store)
        else:
            result = run_matrix(payload, store, handler.server.providers)
        return handler._send(200, result)
    except (ValueError, RecursionError) as err:
        return handler._send(400, {"error": str(err)})
    except (OSError, sqlite3.Error):
        return handler._send(503, {"error": "实验未保存，请使用相同的请求标识重试"})
