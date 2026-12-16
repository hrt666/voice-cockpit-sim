"""Resumable, paired regression of local interaction fixtures.

A unit is one script and one seed. It commits both arms in the existing
idempotent matrix transaction. An interrupted client can safely request that
unit again, even if the first connection broke between commit and verification.
"""

import io
import json
import re
import zipfile
from collections import Counter
from datetime import datetime, timezone

from ..__main__ import compact
from ..interaction import verify_replay
from ..interaction.assistant import PRESETS
from ..interaction_evaluation import evaluate_interaction
from ..provenance import CREDENTIAL, runtime, stage_identity
from ..tasks.schema import EXAMPLES, choice, integer, object_fields, read_script, selection
from ..tasks.service import fingerprint
from ..tasks.variants import withdraw_budget
from ..users.spec import validate_user
from .config import prepare
from .service import run_matrix


CASES = tuple(f"task-{i:02}" for i in range(1, 9)) + ("task-04-withdraw",)
MAX_SEEDS = 20
# Primary failure must occur. Related failures are allowed only if listed.
CONTROLS = {
    "task-04-withdraw": ("withdraw-bound",),
    "task-07": ("cancel-climate", "ledger", "climate-kept"),
    "task-08": ("heard-reference", "unheard-binding"),
}


def make_plan(request):
    object_fields(request, ("request_id", "cases", "seeds", "assistants", "user", "gate"), "批跑计划")
    key, cases, seeds = request["request_id"], request["cases"], request["seeds"]
    arms, gate = request["assistants"], request["gate"]
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key):
        raise ValueError("批跑 request_id 需要 32 位小写十六进制标识")
    if CREDENTIAL.search(compact(request)):
        raise ValueError("批跑配置不能包含凭据")
    selection(cases, CASES, "预制剧本")
    selection(arms, PRESETS, "交互助手")
    if not cases or not 1 <= len(arms) <= 2:
        raise ValueError("请选择预制剧本和 1 至 2 个不同助手")
    if not isinstance(seeds, list) or not 1 <= len(seeds) <= MAX_SEEDS:
        raise ValueError(f"每次需要 1–{MAX_SEEDS} 个种子")
    for seed in seeds:
        integer(seed, 0, 2147483647, "用户种子")
    if len(set(seeds)) != len(seeds):
        raise ValueError("请移除重复的种子")
    choice(gate, ("all_pass", "controls"), "回归门禁")
    if gate == "controls" and (arms != ["outdoors", "premature"] or not CONTROLS.keys() <= set(cases)):
        raise ValueError("负例自检须包含撤销下限、TASK-07、08 和 outdoors / premature 两臂")
    user = validate_user(request["user"], arms[0], {})
    if user.get("mode") != "dynamic" or user.get("provider") != "rules":
        raise ValueError("批跑仅支持本机规则乘员")
    scripts = {key: (withdraw_budget() if key == "task-04-withdraw" else read_script(EXAMPLES / f"{key}.json"))
               for key in cases}
    config = {"cases": cases, "seeds": seeds, "assistants": arms, "gate": gate, "user": user}
    environment = runtime()
    plan_hash = fingerprint({"config": config, "scripts": scripts, "source_sha256": environment["source_sha256"]})
    units = []
    for case in cases:
        for seed in seeds:
            index = len(units)
            # Alternate dispatch order without changing the A/B labels.
            order = list(reversed(arms)) if index % 2 else arms
            units.append({"index": index, "case": case, "seed": seed, "dispatch": order,
                          "batch_id": fingerprint([key, plan_hash, index])[:32]})
    return {"id": key, "schema": "cabin.regression-suite.v1", "created_at": datetime.now(timezone.utc).isoformat(),
            "plan_sha256": plan_hash, "runtime": environment, "config": config, "scripts": scripts, "units": units}


def create_suite(request, store):
    plan = make_plan(request)
    store.save_suite(plan, fingerprint(request))
    return read_suite(plan["id"], store)


def matrix_request(plan, unit):
    return {"request_id": unit["batch_id"], "scenario": {"kind": "task", "script": plan["scripts"][unit["case"]]},
            "inputs": [{"mode": "dynamic", "seed": unit["seed"], "spec": plan["config"]["user"]}],
            "assistants": [{"mode": "text", "id": name} for name in unit["dispatch"]]}


def diagnose(report, expected_config, expected_source):
    score = report["task"]["score"] or {}
    checks = score.get("checks", [])
    coverage = score.get("coverage", [])
    issues = [c for c in checks if c["status"] != "passed"]
    spec = expected_config["scenario"]["script"]["interaction"]
    missing = {c["id"] for c in spec["acceptance"] + spec["forbidden"]} - {c["id"] for c in checks}
    required = {g["id"] for g in spec["intents"] if not g["optional"]
                and g["when"]["kind"] in ("task_active", "playback_active")}
    uncovered = required - {c["step_id"] for c in coverage if c["status"] == "triggered"}
    executed = report["execution"]["status"] == "completed"
    provenance = report.get("provenance", {})
    expected_stage = stage_identity("interaction", expected_config["assistant"]["id"], "completed")
    pair_key = fingerprint({"scene": expected_config["scenario"], "user": expected_config["user"]})
    # A dynamic text pair cannot acquire a strict-audio label by changing an
    # exported flag. Keep this check independent of the full-report checksum.
    aligned = (report["config_sha256"] == fingerprint(expected_config)
               and provenance.get("source_sha256") == expected_source
               and provenance.get("stages") == [expected_stage]
               and provenance.get("evaluator") == "evaluate_interaction"
               and report["task"]["source"] == "evaluate_interaction"
               and report["execution"]["runner"] == "cabin.interaction.run_interaction"
               and report["recording"] == {"input": None, "output": None}
               and report["comparison"] == {"kind": "dynamic_seed", "key": pair_key, "strict_audio": False}
               and report["comparison"]["strict_audio"] is False)
    replay = {"matches": False}
    if executed and aligned:
        try:
            replay = verify_replay(report)
            if replay["matches"] and evaluate_interaction(report) != score:
                replay["score_mismatch"] = True
        except (ValueError, KeyError, IndexError, TypeError, RuntimeError) as error:
            replay["error"] = type(error).__name__
    failures = [c["id"] for c in issues if c["status"] == "failed"]
    if not executed or not aligned or not replay["matches"]:
        status = "error"
    elif uncovered:
        status = "not_triggered"
    elif missing or not checks or any(c["status"] == "insufficient" for c in issues):
        status = "review"
    elif replay.get("score_mismatch"):
        status = "error"
    elif report["task"]["status"] == "unfulfilled" and failures:
        status = "failed"
    elif report["task"]["status"] == "passed" and not issues:
        status = "passed"
    else:
        status = "review"
    return {"run_id": report["run_id"], "assistant": expected_config["assistant"]["id"], "status": status,
            "execution": report["execution"]["status"], "task": report["task"]["status"], "aligned": aligned,
            "report_sha256": fingerprint(report),
            "config_sha256": report["config_sha256"], "comparison_key": report["comparison"]["key"],
            "replay": replay, "issues": issues, "failed_checks": failures, "errors": report["errors"],
            "untriggered": sorted(uncovered), "missing_checks": sorted(missing), "coverage": coverage,
            "commits": len(report["commits"]), "stages": provenance.get("stages", [])}


def evaluate_pair(unit, runs, config):
    """Fail closed on invalid pairs and keep the raw verdict even for expected negative controls."""
    outcome = {"runs": runs, "gate": "failed", "expected_failure": None}
    if ([r["assistant"] for r in runs] != config["assistants"]
            or len({r["comparison_key"] for r in runs}) != 1
            or len({r["run_id"] for r in runs}) != len(runs)):
        return {**outcome, "status": "unpaired"}
    statuses = [r["status"] for r in runs]
    for invalid in ("error", "not_triggered", "review"):
        if invalid in statuses:
            return {**outcome, "status": invalid}
    if len(runs) == 1:
        status = statuses[0]
    else:
        status = {("passed", "passed"): "stable", ("passed", "failed"): "regression",
                  ("failed", "passed"): "improved", ("failed", "failed"): "both_failed"}[tuple(statuses)]
    ok = all(s == "passed" for s in statuses)
    if config["gate"] == "controls" and unit["case"] in CONTROLS:
        primary, *related = CONTROLS[unit["case"]]
        outcome["expected_failure"] = primary
        failed = set(runs[1]["failed_checks"])
        ok = status == "regression" and primary in failed and failed <= {primary, *related}
        if ok:
            status = "expected_failure"
    return {**outcome, "status": status, "gate": "passed" if ok else "failed"}


def run_unit(key, index, store):
    plan = store.suite(key)
    if not plan:
        raise ValueError("批跑计划不存在")
    integer(index, 0, len(plan["units"]) - 1, "配对序号")
    unit = plan["units"][index]
    cached = store.suite_result(key, index)
    if cached:
        return {**unit, **cached}
    if runtime()["source_sha256"] != plan["runtime"]["source_sha256"]:
        raise ValueError("运行器源码已变化。旧结果仍可导出，请新建批跑以避免混用版本。")
    request = matrix_request(plan, unit)
    configs = {c["assistant"]["id"]: c for c, _ in prepare(request, store, {})}
    batch = run_matrix(request, store)
    reports = {r["assistant"]: store.get(r["run_id"]) for r in batch["runs"]}
    runs = [diagnose(reports[name], configs[name], plan["runtime"]["source_sha256"])
            for name in plan["config"]["assistants"] if reports.get(name)]
    result = evaluate_pair(unit, runs, plan["config"])
    store.save_result(key, index, result)
    return {**unit, **result}


def read_suite(key, store):
    plan = store.suite(key)
    if not plan:
        return None
    return summarize_suite(plan, store.suite_results(key))


def summarize_suite(plan, results):
    rows = [{**u, **results.get(u["index"], {"status": "pending", "gate": "pending", "runs": []})}
            for u in plan["units"]]
    gate = "pending" if len(results) < len(rows) else "passed"
    if any(r["gate"] == "failed" for r in rows):
        gate = "failed"
    return {**{k: v for k, v in plan.items() if k not in ("scripts", "units")},
            "rows": rows, "gate": gate, "done": len(results), "total": len(rows),
            "counts": dict(Counter(r["status"] for r in rows)),
            "arm_counts": dict(Counter(run["status"] for row in rows for run in row["runs"])),
            "script_sha256": {k: fingerprint(s) for k, s in plan["scripts"].items()}}


def export_suite(summary, store, target):
    """One replayable v1 JSON per run. Never include the SQLite DB or unrelated recordings."""
    plan = store.suite(summary["id"])
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        def save(name, data):
            archive.writestr(name, json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
        save("summary.json", summary)
        save("plan.json", plan)
        for row in summary["rows"]:
            for run in row["runs"]:
                report = store.get(run["run_id"])
                if report is None:
                    raise OSError("归档缺少运行报告")
                save("runs/" + run["run_id"] + ".json", report)


def download_suite(summary, store):
    data = io.BytesIO()
    export_suite(summary, store, data)
    return data.getvalue()
