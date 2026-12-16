"""CLI for the same persisted suite plan and gate used by the browser."""

import json
import os
import re
import sqlite3
import sys
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ..tasks.schema import EXAMPLES
from .store import RunStore
from .suites import CASES, MAX_SEEDS, create_suite, export_suite, read_suite, run_unit


def parse_seeds(value):
    span = re.fullmatch(r"(\d+)-(\d+)", value.strip())
    if span:
        lo, hi = map(int, span.groups())
        if not 1 <= hi - lo + 1 <= MAX_SEEDS:
            raise ValueError(f"种子区间必须升序且最多包含 {MAX_SEEDS} 个值")
        return list(range(lo, hi + 1))
    return [int(s.strip()) for s in value.split(",")]


def write_archive(path, summary, store):
    if path.suffix.lower() != ".zip":
        raise ValueError("输出文件需要 .zip 扩展名")
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = tmp.name
    try:
        export_suite(summary, store, name)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def run(args):
    store = RunStore(args.runs_dir)
    try:
        if args.resume:
            summary = read_suite(args.resume, store)
            if not summary:
                raise ValueError("找不到要继续的批跑 ID")
        else:
            summary = create_suite({
                "request_id": uuid4().hex, "gate": args.gate, "seeds": parse_seeds(args.seeds),
                "cases": [s.strip().lower() for s in args.cases.split(",")] if args.cases else list(CASES),
                "assistants": [s.strip() for s in args.assistants.split(",")],
                "user": json.loads((EXAMPLES.parent / "users/dynamic.json").read_text(encoding="utf-8")),
            }, store)
        key = summary["id"]
        print(f"suite={key} plan={summary['plan_sha256']} gate={summary['config']['gate']}", flush=True)
        for row in summary["rows"]:
            if row["status"] == "pending":
                row = run_unit(key, row["index"], store)
            details = " ".join(f"{r['assistant']}={r['status']} {','.join(r['failed_checks'])} run={r['run_id']}"
                               for r in row["runs"])
            print(f"{row['case']} seed={row['seed']} {row['status']} {details}", flush=True)
        summary = read_suite(key, store)
        if args.output:
            write_archive(args.output, summary, store)
        print(f"{summary['done']}/{summary['total']} gate={summary['gate']} "
              f"units={summary['counts']} runs={summary['arm_counts']}")
        return 0 if summary["gate"] == "passed" else 1
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"批跑未完成，{error}", file=sys.stderr)
        return 2
