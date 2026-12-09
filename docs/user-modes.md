# 工作台用户输入与模块 5 接口

在仓库根目录执行 `python -m cabin serve`，从中控进入「任务剧本工作台」。每次运行由一份用户 spec 和一个被测助手 ID 决定。三份机器可读的起始配置在 [examples/users](../examples/users)。

| 用户模式 | 输入通道 | 可选助手 | 运行单位 |
| --- | --- | --- | --- |
| 动态用户 `dynamic` | `text` | #7 的五个文本预设 | 当前编辑的剧本，默认规则策略 |
| 真人 `human` | `text` | 同上 | 一次手输一句，看到实际回复后继续 |
| 固定录音 `recording` | `audio` | `cascade`、`cascade-high`、`native` | #6 的单段 WAV 评测 |

动态和真人输入目前只提供文本。录音走 PCM 接口，独立于开放出游剧本的轮数、事件与成功条件。助手列表禁用不兼容的项目，服务端同样校验。真人模式使用键盘，当前工作台没有麦克风采集。

## 调用

Python 入口为 `cabin.users.runtime.run_user(request, *, providers=None)`，同机 HTTP 入口为 `POST /api/users/run`。两者返回相同的 JSON 快照。以下是把实际剧本交给默认规则用户的完整例子。

```python
import json
from pathlib import Path
from cabin.users.runtime import run_user

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

request = {
    "user": load("examples/users/dynamic.json"),
    "script": load("examples/tasks/weekend-open.json"),
    "assistant": "ask-first",
}
snapshot = run_user(request)
print(snapshot["report"]["score"]["verdict"])
print(json.dumps(snapshot, ensure_ascii=False))
```

- `user.version` 固定为 `cabin.user.v1`。动态 spec 的 `preferences` 和剧本私有约束供乘员决策使用，`style` 是一句话的表达风格。规则用户从剧本目标开场，后续依据实际回复、地点卡、仪表和自身感受决策。风格只修饰措辞。
- 真人请求传同一个 `script`，以 `inputs: []` 开始。每次在前缀后追加一个 `{"text":"放点音乐吧。"}` 或明确的结束决定，如 `{"end":"settled"}`，再次调用同一入口。每次在新模拟器上重建确定性前缀，重复提交相同请求会返回相同结果。中途可保存 spec、剧本、助手和输入前缀后继续。
- 固定录音请求传 `user` 和音频助手 ID，可选 `seat`（默认 `driver`）。使用内置设温 WAV 时，`clip` 取 `set-temperature`。上传录音取 `upload`，在请求的 `wav_base64` 传容器字节。沿用 #6 的单声道、16 kHz、16 位 PCM、最多 30 秒约束。未知音频是否得到语义评分，以原音频报告为准。

## 快照

`version` 固定为 `cabin.user-run.v1`。快照包含规范化的 `user`、`assistant`、`status`、文本剧本的 `script_sha256` 与 `report`。真人快照还保留 `inputs`。消费方按以下状态分派。

| 状态 | 可用数据 |
| --- | --- |
| `awaiting_input` | `observation` 含下一轮序号、已生效的仪表观察、乘员感受和上一条公开回复。此时 `report` 为 null。 |
| `completed` | `report` 含最终结果。文本使用 #7 的 `cabin.task-run.v1`（逐轮、提交、证据、评分），音频使用 #6 的 `run_audio` 报告（时间线、输入 PCM 摘要、输出 PCM、提交与录音评分）。音频适配器的执行状态另见 `report.status`。 |

可执行命令与夹具仅由启动工作台的宿主通过 `--user-config PATH` 注册。浏览器与剧本只选择已注册的用户 provider ID。评测证据、成功条件和车机工具只在各自已有的边界内传递。
