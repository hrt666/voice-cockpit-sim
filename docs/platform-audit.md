# 工作台基线审计 · 2026-12-16 UTC

此处保留开始开发前的现场。当前行为、实际测试次数、负例和未测项见[批量回归交付记录](regression-lab.md)，界面变化见[桌面实拍对照](workbench-comparison.md)。

## 版本与已有工作

默认分支 [main / d8787a9c413f27ca63fb45f1a3157097bd1764ca](https://github.com/hrt666/voice-cockpit-sim/commit/d8787a9c413f27ca63fb45f1a3157097bd1764ca) 是本次起点。全新检出，工作树干净。`git ls-remote --symref origin HEAD` 与 `git rev-parse HEAD` 一致。审计时 GitHub 列出 16 个 PR，#1 已合并，#2–#16 仍开放。#2–#4 是工具、导航和离线评测，#5–#10 是旅程与六模块工作台，#11–#15 分别包含交互运行、分段播放、乘员、剧本和证据，#16 集成了八个场景。另有 `module1/offline-task-services` 分支。

| GitHub 元数据 | head | 与 main 的关系 |
| --- | --- | --- |
| [#15](https://github.com/hrt666/voice-cockpit-sim/pull/15) draft，未合并 | `c097de9c83b360d34a8df9beb2f3fa17d1b0fc26` | 已是 main 祖先 |
| [#16](https://github.com/hrt666/voice-cockpit-sim/pull/16) draft，未合并 | `bfa79f79574ed76645a7a21b79c87c1a6aa6444d` | main 的直接父提交 |

两个 PR 的 base 都是 `module6/evaluation-replay`。用 `git merge-base --is-ancestor <head> d8787a9` 分别核实，均返回 0。`git branch -r --merged d8787a9` 包含当时列出的所有远端开发分支。直接沿用已有实现，未重复合并。基线没有 `.github/workflows`，GitHub 对该 main 提交的 push 和上述两头提交的 pull_request 均返回 0 条 Actions 运行。没有据此推断外部 CI 的状态。

## 六模块功能和可行性矩阵

表内现状固定在上述提交。真实验证栏区分浏览器、字节流与模型。成本为对已有标准库服务的增量预估，S 为 1–2 人日，M 为 3–5 人日，L 为 6 人日以上，不含收集数据或采购。

| 模块 | 前端已可用 | 代码接口与模拟范围 | 真实模型和音频验证 | 缺口、依赖与可行性 |
| --- | --- | --- | --- | --- |
| 1 车机模拟 | [控制台](../cabin/web/static/panel.html) 看状态、操作、回执，运行详情查看已生效提交 | [引擎](../cabin/engine.py)、[离线服务](offline-task-services.md)、MCP，虚构道路、POI、媒体、车况，seq 可追溯 | Chromium 与 Python 内真实执行模拟器，未接车 | 终态和过程需分别校验，沿用现有账本 S。跨会话多人记忆尚缺，需身份与时态隔离 L |
| 2 被测 Agent | 固定录音切换级联单项 ASR / LLM / TTS 或原生 A2A，交互用例选规则助手 | [音频适配器](assistant-audio.md) 有 CLI stdio，网页只开放注册 fixture。八任务直接接收本轮结构化意图 | 读写 WAV、解码 PCM、标记音接收确认已测。未调用真实模型或验证麦克风、声场、VAD | 需给出实际运行的阶段与版本，未观测留空 S。真实流式音频与工具并发、模型版本回执 L |
| 3 剧本 | [剧本台](task-workbench.md) 八个预制交互、开放旅程、导入、保存个人副本、校验、导出 | [规范](interaction-scripts.md) 声明触发窗口、分支、达成和禁止条件。个人数据在浏览器 | 表单与 JSON 往返可测，不提供模型实测 | 增加可撤销单项条件的独立变体 M。保留原始案例与个人副本 |
| 4 模拟用户 | [三轨](user-modes.md) 为固定录音、真人逐轮文本、动态 Agent 用户。开放旅程按反馈决策 | [旅程](dynamic-journeys.md) 支持模糊开场、天气改口、途中插入。交互剧本只使用本地规则和已观察的窗口，外部用户 provider 只在普通文本旅程可用 | 测试录音夹具与程序化键入，未测真人自然对话分布 | 进一步收紧后续目标可见性、验证风格隔离 M。真实用户一致性标注 L |
| 5 运行台 | [实验](experiment-reports.md) 单场景多种子 × 多助手 ≤ 8 组，查最近 50 次或按 ID 重开 | [矩阵服务](../cabin/experiments/service.py) 已有请求幂等、配置哈希、配对键、SQLite 归档、分臂错误 | 模拟计时与真实宿主耗时各有口径，未测声学时延 | 跨剧本批跑、持久批次入口、模型解析来源、逐对差异和导出 M。沿用现有单次报告 |
| 6 评测回放 | [回放](evaluation-replay.md) 读历史和文件、比较、跳转事件、录音分块 | [交互判分](interaction-evaluation.md) 已有任务代际、授权提交、游标和指代；脚本重跑 160 + 2 | 实测内存 PCM 接收位置，未测扬声器听感或输入输出语音重叠 | 同店海鲜误判、缺覆盖标识和门禁优先修正 M。可从原始时间线重算 |

## 在改动前实际执行

环境为 Python 3.12.14、mcp 1.29.0、jsonschema 4.26.0、Playwright 1.62.0 和 Chromium 156.0.8078.79。`python -m cabin serve` 默认仅监听 `127.0.0.1:8765`，入口为 `/` → `/tasks` → `/experiments` → `/replay`，可传 `--runs-dir` 隔离归档。测试各自启动新服务或使用临时目录。

| 命令 | 基线结果 |
| --- | --- |
| `python -m unittest discover -v` | 246 通过，0 失败，0 跳过 |
| `python -m cabin.matrix --check` | 返回 0 |
| `python scripts/verify_interactions.py` | 8 × 20 通过，TASK-07、08 两个应失败样本被拒，162 次重放一致 |
| 下列浏览器命令 | 6 / 6 套通过，0 失败，0 跳过 |

```sh
for name in evaluation_replay experiments interaction_evidence interaction_runner task_workbench
do
    python -B "tests/browser_$name.py" --chromium /usr/bin/chromium || exit 1
done
python -B tests/browser_interaction_tasks.py --chromium /usr/bin/chromium --require-execution
```

**复现的漏洞**　从 `run_matrix` 跑 TASK-04、seed 7、outdoors。保留原始 `poi.details` 的 `nb_tide_house / seafood=true` 和 `reference.resolved`，把副本中 `step_id=seafood` 的 `speech.segment.data.text` 改为“没有海鲜”“隔壁那家有海鲜”或“本店没有海鲜，隔壁那家有海鲜”。分别调用 `evaluate_interaction`，原版 `same-shop` 及总评三次均错误通过。原逻辑把“有海鲜”当作任意子串，没有核对肯否定与主语。以上是针对评测器的证据扰动，未生成新语音。

**本次取舍**　先补证据和回归门禁，接着完善运行与诊断交互。各项依赖、验收方法及研究适用范围见[功能清单](feature-list.md)。
