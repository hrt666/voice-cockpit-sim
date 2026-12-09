"""Resolve a bounded matrix into data-only snapshots before starting any runner."""

import re
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from ..__main__ import compact
from ..audio.config import ROLES, validate_config
from ..audio.fixtures import FIXTURES
from ..audio.pcm import describe, read_wav
from ..tasks import service as tasks
from ..tasks.schema import choice, integer, object_fields, string, validate

MAX_ARMS = 8
MAX_WAV_BYTES = 1_048_576
FIXTURE = Path(__file__).resolve().parents[2] / "examples" / "assistants" / "set-temperature.wav"
CREDENTIAL = re.compile(
    r"\b(?:sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9_]{20,}|"
    r"Bearer\s+[A-Za-z0-9._~+/-]{8,}|(?:api[_-]?key|access[_-]?token)\s*[=:]\s*[^\s,;]+)"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----", re.IGNORECASE)

AUDIO_SCENE = {"id": "own_zone_20c", "title": "当前座位设为 20 °C", "kind": "audio", "script": None}


def recording(wav, source):
    pcm = read_wav(BytesIO(wav))
    digest = sha256(wav).hexdigest()
    info = {**describe(pcm), "sha256_wav": digest, "bytes_wav": len(wav), "source": source,
            "id": "set-temperature" if source == "fixture" else digest}
    return info, pcm


def register_wav(store, wav):
    if not 0 < len(wav) <= MAX_WAV_BYTES:
        raise ValueError("WAV 文件上限为 1 MiB")
    info, _ = recording(wav, "upload")
    store.add_recording(info, wav)
    return info


def catalog(store):
    task_catalog = tasks.catalog()
    builtin, _ = recording(FIXTURE.read_bytes(), "fixture")
    return {"max_arms": MAX_ARMS, "audio_scene": AUDIO_SCENE, "tasks": task_catalog["examples"],
            "text_assistants": task_catalog["assistant_presets"], "default_persona": task_catalog["default_persona"],
            "adapters": {role: list(options) for role, options in FIXTURES.items()},
            "recordings": [builtin, *store.recordings()]}


def resolve_assistant(value, family):
    if not isinstance(value, dict):
        raise ValueError("被测助手需要配置对象")
    if family == "task":
        if value.get("mode") != "text":
            raise ValueError("动态任务剧本需要文本助手；级联与 A2A 需要固定 WAV 音频场景")
        object_fields(value, ("mode", "id"), "文本助手")
        choice(value["id"], tasks.PRESETS, "文本助手")
    else:
        if value.get("mode") not in ("cascade", "native"):
            raise ValueError("固定 WAV 场景需要级联或原生 A2A，无法运行文本助手")
        validate_config(value)
        if any(value[role] == "stdio" for role in ROLES[value["mode"]]):
            raise ValueError("工作台只运行已注册的本地夹具；stdio 需要独立协议对端")
    return deepcopy(value)


def prepare(request, store):
    object_fields(request, ("request_id", "scenario", "assistants", "inputs"), "实验请求")
    if CREDENTIAL.search(compact(request)):
        raise ValueError("实验配置中包含凭据，请移除后重试")
    if not isinstance(request["request_id"], str) or not re.fullmatch("[0-9a-f]{32}", request["request_id"]):
        raise ValueError("request_id 需要 32 位小写十六进制标识")
    assistants, inputs = request["assistants"], request["inputs"]
    if not isinstance(assistants, list) or not isinstance(inputs, list) or not 1 <= len(assistants) * len(inputs) <= MAX_ARMS:
        raise ValueError(f"每次需要 1 至 {MAX_ARMS} 组助手 × 输入组合")
    scene = request["scenario"]
    if not isinstance(scene, dict):
        raise ValueError("场景需要对象")
    family = scene.get("kind")
    if family == "task":
        object_fields(scene, ("kind", "script"), "任务场景")
        script = validate(scene["script"])
    elif family == "audio":
        object_fields(scene, ("kind", "id"), "音频场景")
        choice(scene["id"], [AUDIO_SCENE["id"]], "音频场景")
    else:
        raise ValueError("场景需要选择 task 或 audio")
    arms = [resolve_assistant(a, family) for a in assistants]
    if len({a["id"] for a in arms}) != len(arms):
        raise ValueError("同批助手的 id 必须唯一")
    if len({tasks.fingerprint(v) for v in inputs}) != len(inputs):
        raise ValueError("存在重复的输入条件")
    recordings = {}
    configs = []
    for selected in inputs:
        pcm = None
        if not isinstance(selected, dict):
            raise ValueError("用户输入需要配置对象")
        if family == "task":
            if selected.get("mode") != "dynamic":
                raise ValueError("任务剧本需要动态文本乘员")
            object_fields(selected, ("mode", "seed", "persona"), "动态用户")
            integer(selected["seed"], 0, 2147483647, "用户种子")
            string(selected["persona"], "乘员人设")
            resolved = deepcopy(script)
            resolved["environment"]["seed"] = selected["seed"]
            scenario = {"kind": family, "id": script["id"], "title": script["title"], "script": resolved}
            user = dict(selected)
        else:
            if selected.get("mode") != "fixed_wav":
                raise ValueError("音频场景需要已固定的 WAV 种子")
            object_fields(selected, ("mode", "seat", "recording_id"), "固定录音")
            choice(selected["seat"], ("driver", "passenger", "unknown"), "座位")
            key = selected["recording_id"]
            if not isinstance(key, str) or (key != "set-temperature" and not re.fullmatch("[0-9a-f]{64}", key)):
                raise ValueError("录音种子标识无效")
            if key not in recordings:
                builtin = key == "set-temperature"
                wav = FIXTURE.read_bytes() if builtin else store.wav(key)
                recordings[key] = recording(wav, "fixture" if builtin else "upload")
            info, pcm = recordings[key]
            scenario = AUDIO_SCENE
            user = {**selected, "recording": info}
        for assistant in arms:
            configs.append(({"scenario": scenario, "user": user, "assistant": assistant}, pcm))
    return configs
