"""CLI for reproducible, single-clip assistant comparisons."""

import sys
from pathlib import Path

from ..__main__ import save_log
from .config import ROLES, read_config
from .pcm import describe, read_wav
from .runner import run_audio


def add_arguments(parser):
    parser.add_argument("--config", type=Path, action="append", required=True,
                        help="助手 JSON 配置，每个 --config 从同一初始车况运行一次")
    parser.add_argument("--input", type=Path, required=True, help="同一份 16 kHz 单声道 PCM16 WAV")
    parser.add_argument("--seat", choices=("driver", "passenger", "unknown"), default="driver",
                        help="宿主提供的可信座位")
    parser.add_argument("--report", type=Path, help="保存含 PCM、时间线及可回放车机事件的 JSON")


def run_cli(args):
    try:
        configs = [read_config(path) for path in args.config]
        if len({config["id"] for config in configs}) != len(configs):
            raise ValueError("同一次运行的配置 id 须唯一")
        if args.report and args.report.resolve() in {p.resolve() for p in [args.input, *args.config]}:
            raise ValueError("报告须与输入 WAV 及配置使用不同路径")
        pcm = read_wav(args.input)
        runs = [run_audio(config, pcm, seat=args.seat) for config in configs]
        if args.report:
            save_log(args.report, [{"schema": "cabin.audio.v1", "clock": "event_order",
                                    "input_audio": describe(pcm), "seat": args.seat, "runs": runs}])
    except (OSError, ValueError) as err:
        print(f"音频实验输入输出错误：{err}", file=sys.stderr)
        return 2

    uses_stdio = any(c[role] == "stdio" for c in configs for role in ROLES[c["mode"]])
    stream = sys.stderr if uses_stdio else sys.stdout
    input_event = runs[0]["timeline"][0]
    print(f'输入 {input_event["source"]}  PCM SHA-256 {input_event["sha256_pcm"]}', file=stream)
    for run in runs:
        config, audio = run["config"], run["output_audio"]
        climate = run["final_state"]["climate"]
        print(f'{config["id"]} ({config["mode"]})  {run["score"]["status"]}  '
              f'提交 {len(run["commits"])} 次  主驾 {climate["driver"]} °C / 副驾 {climate["passenger"]} °C  '
              f'输出 {audio["chunks"]} 块 {audio["source"]} {audio["sha256_pcm"][:12]}', file=stream)
        if run["error"]:
            print(f'适配器错误：{run["error"]}', file=sys.stderr)
    if any(run["status"] == "error" for run in runs):
        return 2
    return 0 if all(run["score"]["status"] == "matched" for run in runs) else 1
