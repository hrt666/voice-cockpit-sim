"""Local implementation identity, kept separate from configuration names and model claims."""

import platform
import re
import subprocess
from functools import lru_cache
from hashlib import sha256
from pathlib import Path


CREDENTIAL = re.compile(
    r"\b(?:sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9_]{20,}|"
    r"Bearer\s+[A-Za-z0-9._~+/-]{8,}|(?:api[_-]?key|access[_-]?token)\s*[=:]\s*[^\s,;]+)"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----", re.IGNORECASE)
ROOT = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def runtime():
    """Snapshot this service process once. Source archives need neither Git nor a remote."""
    digest = sha256()
    for path in sorted(ROOT.rglob("*.py")):
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
        digest.update(sha256(path.read_bytes()).digest())
    commit = None
    if (ROOT.parent / ".git").exists():
        try:
            rev = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT.parent,
                                 capture_output=True, text=True, timeout=2, check=True).stdout.strip()
            if re.fullmatch(r"[0-9a-f]{40,64}", rev):
                commit = rev
        except (OSError, subprocess.SubprocessError):
            pass
    return {"git_commit": commit, "source_sha256": digest.hexdigest(), "python": platform.python_version()}


def stage_identity(role, adapter, state, metadata=None):
    # A registry fixture is a piece of local code. Its version is a content
    # fingerprint, never the operator's chosen arm label or an invented model.
    identity = {"role": role, "adapter": adapter, "state": state, "source": "not_started",
                "requested_model": None, "resolved_model": None, "model_revision": None, "fixture_sha256": None}
    if state == "not_started":
        return identity
    if adapter == "stdio":
        return {**identity, "source": "peer_reported" if metadata else "unknown", **(metadata or {})}
    key = "\0".join([role, adapter, runtime()["source_sha256"]])
    return {**identity, "source": "local_fixture", "fixture_sha256": sha256(key.encode()).hexdigest()}


def peer_identity(message):
    """A peer may report identity, but never supply arbitrary provider options or credentials."""
    keys = ("requested_model", "resolved_model", "model_revision")
    if any(not isinstance(message.get(k), str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/@+-]{0,127}", message[k])
           or CREDENTIAL.search(message[k]) for k in keys):
        raise ValueError("模型标识或版本无效")
    return {k: message[k] for k in keys}
