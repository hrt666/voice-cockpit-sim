"""Project host-observed evidence and the original evaluator verdict into the run contract."""

from datetime import datetime, timezone
from itertools import takewhile
from time import perf_counter_ns
from uuid import uuid4

from ..audio.runner import run_audio
from ..engine import Engine
from ..tasks import service as tasks
from .config import prepare


class Timeline:
    def __init__(self):
        self.start = perf_counter_ns()
        self.rows = []
        self.stage = "input"

    def elapsed(self):
        return round((perf_counter_ns() - self.start) / 1_000_000, 3)

    def add(self, kind, stage, data, *, turn=None, seq=None, measured=True):
        self.rows.append({"order": len(self.rows) + 1, "kind": kind, "stage": stage, "turn": turn,
                          "elapsed_ms": self.elapsed() if measured else None, "engine_seq": seq, "data": data})

    def audio(self, kind, *, stage=None, engine_seq=None, **data):
        if kind == "stage.started":
            self.stage = stage
        self.add(kind, stage or self.stage, data, turn=1, seq=engine_seq)


def record_text_events(trace, turns, ledger):
    # Task runners expose turn order and the simulator sequence, not per-stage wall time.
    by_turn = {}
    number = 0
    for row in ledger:
        if row["kind"] == "user.utterance":
            number += 1
        if row["kind"] == "user.utterance" or row["kind"].startswith("tool."):
            by_turn.setdefault(number, []).append(row)
    for turn in turns:
        number = turn["turn"]
        for change in turn.get("events", []):
            trace.add("world.event", "world", change, turn=number, measured=False)
        for row in by_turn.get(number, []):
            stage = "user" if row["kind"] == "user.utterance" else "simulator"
            trace.add(row["kind"], stage, row["data"], turn=number, seq=row["seq"], measured=False)
        if turn["assistant"]:
            trace.add("assistant.reply", "assistant", turn["assistant"], turn=number, measured=False)
        trace.add("world.observe", "world", turn["after"], turn=number, measured=False)


def missing(report, field, reason):
    report["missing_data"].append({"field": field, "reason": reason})


def execute_audio(report, pcm, trace):
    config = report["config"]
    report["recording"]["input"] = config["user"]["recording"]
    result = run_audio(config["assistant"], pcm, seat=config["user"]["seat"], observe=trace.audio)
    report.update(engine_events=result["engine_events"], initial_state=result["initial_state"],
                  final_state=result["final_state"], commits=[{**c, "turn": 1} for c in result["commits"]])
    output = result["output_audio"]
    if output["samples"]:
        report["recording"]["output"] = {k: v for k, v in output.items() if k != "pcm_b64"}
    else:
        missing(report, "recording.output", "运行器没有收到输出 PCM")
    score = result["score"]
    verdict = {"matched": "passed", "unfulfilled": "unfulfilled", "unscored": "unscored", "incomplete": "unscored"}
    report["task"].update(status=verdict[score["status"]], score=score)
    if result["error"] is not None:
        report["execution"]["status"] = "failed"
        report["errors"].append({"stage": trace.stage, "code": "adapter_error", "message": result["error"]})
        missing(report, "task.verdict", "音频阶段失败，判据未完成")
    elif score["status"] == "unscored":
        missing(report, "task.verdict", "输入录音没有配套判据")
    if config["assistant"]["mode"] == "native":
        missing(report, "asr.transcript", "原生 A2A 仅暴露音频与工具协议")
    missing(report, "acoustic_latency_ms", "本机观测起止于适配器，未测量采集和扬声器播放")


def execute_text(report, trace):
    config = report["config"]
    engine, result = tasks.run_task(config["scenario"]["script"], assistant=config["assistant"]["id"],
                                    persona=config["user"]["persona"])
    turns, ledger, score = result["turns"], engine.events, result["score"]
    initial = list(takewhile(lambda row: row["data"].get("op") != "utterance", ledger))
    report.update(turns=turns, engine_events=ledger, initial_state=Engine.replay(initial).inspect()["state"],
                  final_state=engine.inspect()["state"],
                  commits=[{**c, "turn": t["turn"]} for t in turns for c in t["commits"]])
    report["task"].update(status={"passed": "passed", "failed": "unfulfilled", "review": "review"}[score["verdict"]],
                          score=score)
    record_text_events(trace, turns, ledger)
    missing(report, "recording.input", "动态文本乘员没有输入录音")
    missing(report, "recording.output", "文本助手没有输出录音")
    missing(report, "timeline.elapsed_ms", "文本轮次提供事件顺序与模拟分钟，未测量各阶段耗时")


def execute(config, pcm, batch_id):
    audio = pcm is not None
    user = config["user"]
    if audio:
        condition = {"scene": config["scenario"], "seat": user["seat"], "sha256_wav": user["recording"]["sha256_wav"],
                     "sha256_pcm": user["recording"]["sha256_pcm"]}
    else:
        condition = {"scene": config["scenario"], "user": user}
    trace = Timeline()
    report = {"schema": "cabin.experiment-run.v1", "run_id": uuid4().hex, "batch_id": batch_id,
              "created_at": datetime.now(timezone.utc).isoformat(), "config": config,
              "config_sha256": tasks.fingerprint(config),
              "comparison": {"kind": "fixed_wav" if audio else "dynamic_seed",
                             "key": tasks.fingerprint(condition), "strict_audio": audio},
              "execution": {"status": "completed", "runner": "cabin.audio.runner.run_audio" if audio
                            else "cabin.tasks.service.run_task", "duration_ms": None},
              "task": {"status": "unscored", "source": "score_clip" if audio else "evaluate_task", "score": None},
              "recording": {"input": None, "output": None}, "timeline": trace.rows, "errors": [], "commits": [],
              "engine_events": [], "turns": [], "initial_state": None, "final_state": None, "missing_data": []}
    trace.add("runner.started", "runner", {})
    try:
        if audio:
            execute_audio(report, pcm, trace)
        else:
            execute_text(report, trace)
    except Exception as exc:
        # An unexpected runner failure must leave this arm addressable and other arms runnable.
        # Exception text may contain adapter internals; only its type crosses the report boundary.
        report["execution"]["status"] = "failed"
        report["errors"].append({"stage": "runner", "code": "runner_error", "message": type(exc).__name__})
        missing(report, "runner.result", "运行器未返回完整证据，缺失的提交记录和评分均未知")
    trace.add("runner." + ("failed" if report["errors"] else "finished"), "runner", {})
    report["execution"]["duration_ms"] = trace.elapsed()
    return report


def run_matrix(request, store):
    configs = prepare(request, store)
    batch_id = request["request_id"]
    return store.save_batch(batch_id, tasks.fingerprint(request),
                            lambda: (execute(config, pcm, batch_id) for config, pcm in configs))
