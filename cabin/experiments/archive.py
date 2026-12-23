"""Read-only verification of a bounded local suite archive, without extraction or a database."""

import io
import re
import zipfile
import zlib

from ..tasks.schema import parse
from ..tasks.service import fingerprint
from .config import prepare
from .suites import CASES, MAX_SEEDS, diagnose, evaluate_pair, make_plan, matrix_request, summarize_suite


MAX_ARCHIVE = 16 * 1024 * 1024
MAX_ENTRY = 2 * 1024 * 1024
MAX_EXPANDED = 96 * 1024 * 1024


def _members(archive):
    entries = archive.infolist()
    if len(entries) > len(CASES) * MAX_SEEDS * 2 + 2 or sum(e.file_size for e in entries) > MAX_EXPANDED:
        raise ValueError("回归包条目数或展开大小超出上限")
    names = set()
    for entry in entries:
        name = entry.filename
        if (entry.file_size > MAX_ENTRY or entry.flag_bits & 1
                or entry.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)
                or name in names or entry.orig_filename != name
                or not re.fullmatch(r"(?:summary|plan|runs/[0-9a-f]{32})\.json", name)):
            raise ValueError("包内文件未受支持、过大或重名")
        names.add(name)
    return names


def _verify(archive):
    remaining = _members(archive)

    def load(name):
        if name not in remaining:
            raise ValueError(f"缺少或重复使用文件 {name}")
        remaining.remove(name)
        with archive.open(name) as entry:
            return parse(entry.read(MAX_ENTRY + 1), MAX_ENTRY)

    plan, summary = load("plan.json"), load("summary.json")
    # Rebuild only the repository's known fixture scripts and allowed assistants.
    # Never execute a bundled script or a provider command supplied by the archive.
    canonical = make_plan({"request_id": plan["id"], **plan["config"]})
    if plan["runtime"]["source_sha256"] != canonical["runtime"]["source_sha256"]:
        raise ValueError("运行器源码不同，请使用生成归档时的版本校验")
    canonical.update(created_at=plan["created_at"], runtime=plan["runtime"])
    if fingerprint(plan) != fingerprint(canonical) or len(summary["rows"]) != len(plan["units"]):
        raise ValueError("批跑计划与本机剧本、配置或组数不符")
    results = {}
    for unit, row in zip(plan["units"], summary["rows"]):
        if row["status"] == "pending":
            continue
        configs = {c["assistant"]["id"]: c for c, _ in prepare(matrix_request(canonical, unit), None, {})}
        runs = []
        label = f"{unit['case']} seed={unit['seed']}"
        for arm in row["runs"]:
            key = arm["run_id"]
            if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
                raise ValueError("运行标识无效")
            report = load("runs/" + key + ".json")
            if fingerprint(report) != arm["report_sha256"]:
                raise ValueError(f"{label} / {key} 的完整报告摘要与批次不符")
            expected = configs[arm["assistant"]]
            if (report["schema"] != "cabin.experiment-run.v1" or report["run_id"] != key
                    or report["batch_id"] != unit["batch_id"] or fingerprint(report["config"]) != fingerprint(expected)):
                raise ValueError(f"{label} 的运行标识或配置不匹配")
            result = diagnose(report, expected, plan["runtime"]["source_sha256"])
            if (result["status"] == "error" or not result["replay"]["matches"]
                    or result["replay"].get("score_mismatch")):
                replay = result["replay"]
                evidence = replay.get("first_difference", replay.get("field", "版本或评分"))
                raise ValueError(f"{label} / {key} 重放不一致，检查 {evidence}")
            runs.append(result)
        result = evaluate_pair(unit, runs, plan["config"])
        if result["status"] == "unpaired" or fingerprint({**unit, **result}) != fingerprint(row):
            raise ValueError(f"{label} 的配对、评分或证据不一致")
        results[unit["index"]] = result
    if remaining or fingerprint(summarize_suite(plan, results)) != fingerprint(summary):
        raise ValueError("门禁统计或归档文件清单不一致")
    return {k: summary[k] for k in ("id", "plan_sha256", "done", "total", "gate", "counts", "arm_counts")}


def verify_archive(data):
    if not 0 < len(data) <= MAX_ARCHIVE:
        raise ValueError("ZIP 须在 16 MiB 以内")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return _verify(archive)
    except (zipfile.BadZipFile, zlib.error, RuntimeError, OSError, KeyError, TypeError, AttributeError, IndexError,
            UnicodeError, EOFError, OverflowError) as error:
        raise ValueError("ZIP 已损坏，或缺少可重算的回归记录") from error
