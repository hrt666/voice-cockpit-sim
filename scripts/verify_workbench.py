"""Run the local UI acceptance suites in separate processes and temporary databases."""

import argparse
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", type=Path, help="本机可执行文件。省略时使用 Playwright 的 Chromium")
    parser.add_argument("--artifacts", type=Path, help="保存工作台主路径的截图与导出文件")
    parser.add_argument("--full-matrix", action="store_true", help="追加 360 份浏览器与 CLI 报告的独立比对")
    args = parser.parse_args()
    suites = sorted((ROOT / "tests").glob("browser_*.py"))
    required = {"browser_interaction_tasks", "browser_lab_queue", "browser_regression_lab"}
    missing = required - {test.stem for test in suites}
    if missing:
        parser.error("缺少必需套件 " + ", ".join(sorted(missing)))
    failures = []
    for test in suites:
        cmd = [sys.executable, "-B", str(test)]
        if args.chromium:
            cmd.extend(["--chromium", str(args.chromium.absolute())])
        if test.stem == "browser_interaction_tasks":
            cmd.append("--require-execution")
        if test.stem == "browser_lab_queue" and args.artifacts:
            cmd.extend(["--artifacts", str(args.artifacts.absolute())])
        if test.stem == "browser_lab_queue" and args.full_matrix:
            cmd.append("--full-matrix")
        print(f"\n== {test.stem} ==", flush=True)
        if subprocess.run(cmd, cwd=ROOT).returncode:
            failures.append(test.stem)
    print(f"\n浏览器套件通过 {len(suites) - len(failures)}/{len(suites)}，失败 {len(failures)}", flush=True)
    if failures:
        print("请检查 " + ", ".join(failures), file=sys.stderr)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
