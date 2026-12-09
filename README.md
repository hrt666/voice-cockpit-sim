# 车载语音 Agent 评测平台

## 打开本机工作台

```sh
python -m cabin serve
```

在同一台电脑打开 [任务剧本工作台](http://127.0.0.1:8765/tasks)。页面顶部的「预制交互剧本」直接列出 TASK-01 至 TASK-08。点编号或标题即可运行，修改后可保存为自己的副本。剧本库也提供「两小时的周末去处」和「驻车等人」，可用表单编辑开场目标、私有约束和可观察事件。可以校验并保存到浏览器、导入导出剧本、切换本地助手试跑，在同一页查看乘员改口、每笔车机提交和判分依据。中控首页与剧本工作台可以互相进入。[八个预制剧本与验收条件](docs/interaction-scripts.md) · [任务剧本手册](docs/task-workbench.md)

在同一工作台的「用户模式」选择动态 Agent、真人手输或固定 WAV。动态用户默认使用可复现规则，可以单独设置一句话表达风格。真人能读取助手的实际回复并逐轮发言。固定录音支持 #6 的级联和原生 PCM 夹具。兼容组合、接入本地用户命令、模块 5 的 Python / HTTP 入口和用户快照见[用户模式手册](docs/user-modes.md)。

动态文本旅程从乘员一句模糊的出游目标开始。乘员根据助手实际上推荐了哪里、怎样回答、仪表上出现了什么，逐步决定要不要出发、去哪里、是否过夜。出发后仍可临时要求加经停、了解目的地、听歌、打模拟电话或调空调。运行使用 Python 3.10+ 标准库和虚构地点。

## 在网页比较助手

从任务工作台选择动态用户、固定录音或已完成的真人对话，点「带入实验运行台」，即可保留当次输入和助手配置。也可从中控直接进入[实验运行台](http://127.0.0.1:8765/experiments)。选「当前座位设为 20 °C」，添加一个原生 A2A 对照助手，以同一 WAV 和主驾座位运行。也可以选两组级联，单独更换 ASR、LLM 或 TTS。打开每组结果可核对转写、输出摘要、设温前后值与实际提交。换成已保存的剧本后，可按用户种子与文本助手做至多八组的小矩阵。保留页面链接或 run ID，重启工作台后仍可打开结果。[运行报告与模块 6 接口](docs/experiment-reports.md)

从「运行详情」点击「评测与回放」，可打开同批固定录音的 A/B 两侧，也可选择其他历史 run。按轮次、模拟分钟、宿主时间或输出音轨定位，核对工具回执、授权提交、状态差值与助手原话。回放页也可直接打开旧版 JSON 报告。[评测证据与回放手册](docs/evaluation-replay.md)

## 先跑同一位乘员的三种旅程

```sh
python -m cabin journey --seed 7 --assistant outdoors
python -m cabin journey --seed 7 --assistant indoors
python -m cabin journey --seed 7 --assistant outdoors --weather showers
```

第一趟接受芦光湖的建议并打算住一晚，第二趟选择纸灯工坊当天往返。第三趟先问芦光湖的情况，看到阵雨预报后改选室内。用 `--persona '只做功课，喜欢自然，今天不定。'` 可体验不选目的地的合理结局。参数、逐轮数据、评分规则和本地助手接入见[动态旅程使用手册](docs/dynamic-journeys.md)。

## 用同一份音频切换被测助手

```sh
d=examples/assistants
python -m cabin audio --input "$d/set-temperature.wav" --config "$d/cascade.json" --config "$d/cascade-high.json"
python -m cabin audio --input "$d/set-temperature.wav" --config "$d/cascade.json" --config "$d/native.json"
```

第一组只换 TTS，第二组比较级联与原生 PCM 接口。输入是同一段合成设温语音，每份配置使用独立车机，报告可核对输出音频、工具回执及实际温度。内置助手使用确定性夹具，四种阶段均可换为本地 JSONL 对端。配置、协议和回放方法见[被测助手接入手册](docs/assistant-audio.md)。

## 底层车机与历史回归

原有模拟车机用同一套状态与提交账本，比较 **9 个领域工具**或 **32 个平铺工具**。以下导航、跨域和固定轨迹演示可用于独立回归。

### 单独运行导航选路

[导航专章](docs/navigation-intents.md) 按“找地方／决定怎么走／开始或控制引导／只改现有行程／了解进度或调整播报”列出高德公开依据、车型语音证据、模型工具和支持范围。

```sh
python -m cabin.navigation_demo --view grouped --log navigation.events.jsonl
python -m cabin replay navigation.events.jsonl
python -m cabin.navigation_demo --view flat
```

演示中的两个“走刚才第二条”具有不同原因。操作员手动将目的地改到南站后，旧北站方案返回 `stale_plan`，此时南站仍在引导。另一场景中，车一直停在原地，行程修订号保持 0。初次展示 A 最快、B 最短；后台随后刷新为 A 最快、C 避收费。旧 B 的展示编号返回 `stale_candidates`，查询仍为空闲。只有重新给乘员展示 A/C 并取得新选择后才启动 C。

每个预览回包有 `plan_id`、`route_revision`、`candidate_generation`。每条路线的 `route_id` 标识固定路线内容，`option_id` 标识它在这一份计划里的候选，`ordinal` 是向乘员展示的序号。宿主保存**实际展示或拟播的那份列表**，收到指代时用其中的 `plan_id + option_id` 提交。后台新结果应单独保存，直到重新展示。服务端拒绝以列表下标、路线指纹或策略名代替票据，也不会从工具回包推断乘员已经看见或听到。行前计划允许并行比较；行程已启动或暂停时，独立预览可继续计算，切换在途备选属预留能力。

**基线与验收。** 本次从 [PR #2](https://github.com/hrt666/voice-cockpit-sim/pull/2) 的头分支 `phase2/capabilities-mcp`、提交 `ae37b24d691d1fcfb2a502c8485cf1d9fa76614d` 派生独立源码目录。该提交、本地二期源码和上期 ZIP 的 32 个文件逐项一致，二期 ZIP SHA-256 为 `8f4022750127b08e3e4d1a5d6ca0080abccf2ef3aa2bc604124c001ed1149fff`。本期完整测试 95 项，覆盖分组和平铺 stdio、官方 Python SDK、并发选择、手动改动、两类过期与重放。新导航演示每个视图记录 117 条事件。高德文档仅用于核对场景，运行无需地图 Key、设备定位或在线算路。

## 复跑二期跨域场景

在解包后含有 `cabin/` 的目录执行以下命令。前两行逐回合验证未选车窗、途经点、终点、偏好、温区以及丢回执后的副作用，最后两行用新引擎核验运行日志。

```sh
python -m cabin.catalog scenario --view grouped --log grouped.events.jsonl
python -m cabin.catalog scenario --view flat --log flat.events.jsonl
python -m cabin replay grouped.events.jsonl
python -m cabin replay flat.events.jsonl
```

该夹具先将左后窗设为 35%，在丢回执后查询、重试；随后副驾要求打开前排，左前被拒、右前打开。导航连续添加两站，预览另一个终点，再替换其中一站并删除另一站。最后仍去云桥北站东入口，保留避收费偏好，经临江西路的诊所。两视图各执行 16 次业务调用、9 次提交、98 条事件。两份日志可逐字节比较；这组结果检验执行语义，模型准确率和时延需单独试验。

## 接入、清单和研究资料

| 要查看或运行的内容 | 入口 |
|---|---|
| 逐项研究证据、权限与中文验收例 | [能力矩阵](docs/capability-matrix.md)；[机器可读目录](docs/capabilities.json) |
| 核对目录与代码是否同步 | `python -m cabin.matrix --check` |
| 导出已实现操作、分组名、动作和 schema | `python -m cabin.catalog operations` |
| 获取模型将看到的描述与输入限制 | `python -m cabin.catalog tools --view grouped` 或 `--view flat` |
| 启动可连接的 MCP 进程 | `python -m cabin.mcp --view grouped --seat driver --profile standard --log session.events.jsonl`；[客户端配置与协议示例](docs/mcp.md) |
| 成对比较两种工具描述 | [A/B 场景、计分分母、token 与耗时口径](docs/ab-evaluation.md) |
| 运行所有测试 | `python -m unittest discover -s tests -v` |
| 运行第一版中控 | `python -m cabin serve --port 8765`，同机浏览器打开 `http://127.0.0.1:8765/` |

**目录口径。** 64 个稳定 ID 对应 32 个可执行原子、32 个预留原子。可执行项中 6 个沿用或扩展 MVP，24 个在二期新增，2 个在导航专项新增。车窗目标数、旧命令名、MCP 工具分组及文献数量均不重复计数。预留动作不向模型注册。多个车型手册可以佐证意图存在，各自的硬件、语音与安全权限仍须分别核对。

**调用路径。** MCP 层在 `cabin/mcp.py` 处理 JSON-RPC 生命周期。接口层在 `cabin/registry.py` 将呈现给模型的工具和动作解析为原子 ID。领域层在 `cabin/windows.py`、`navigation.py`、`hvac.py` 计算变更和结果。引擎串行负责日志、幂等和提交，查询或预览只能产生读取回执。混合读写的分组以保守的写工具注解暴露，单个动作的读写属性见原子目录。

**座位、配置与重试。** 通过可信宿主的命令行参数或引擎环境事件给出座位、配置。默认座位未知，仅凭请求参数不能升为主驾。standard 为四扇电窗及可用地图夹具；basic 为前排电窗、无通风预设／后风挡除雾及无地图服务的固定组合。basic 可由可信手动事件装入已有路线，随后查询、暂停、恢复或取消。两者都是测试配置，与厂商车型没有一一对应关系。理想执行器会在同一逻辑提交内更新获准车窗的 target 与 actual，0 为全关、100 为全开。结果逐窗列举，未选窗不变。按同一操作、参数、可信座位和业务 request_id 重试可取得原结果；需要观察最新状态时换新 request_id。

**第一版兼容。** `Engine.observe()` 与 `vehicle.observe` 保留 MVP 快照，扩展状态分别从 `window.get`、`trip.status`、`hvac.get` 读取。`python -m cabin tools` 保留原有六个工具的定义。旧版 `nav.start` 在已有路线时仍可重新设置目的地；二期 `trip.start` 只接受空闲状态，修改既有终点用 `trip.replace_destination` 以保留经停与偏好。新运行记录事件版本 3。重放 v1/v2 会沿用当时的工具集和回执格式；v2 的预览不会在重放时新增计划编号。当时尚不存在的工具也会保留原有拒绝。正常退出的 MCP 进程可将事件写入 `--log` 指定的文件。

**二期基线验收。** 阶段二交付验收共 72 项，原有 30 项测试文件保持原样。官方 Python SDK 1.29.0 和直接 stdio JSON-RPC 均实测通过 initialize、tools/list、tools/call。测试含两种工具视图、部分成功、跨视图重试、历史日志重放与目录快照校验。可选的 SDK 或 JSON Schema 开发依赖缺失时，对应用例会跳过；基础运行无需安装它们。本地中控延续第一版五项状态视图，二期域由 MCP 和新 CLI 操作。当前没有真实地图、充电占用、执行器反馈、模型调用或声学计时。下一阶段可按已列预留项接入可控的故障与延时夹具，或按 A/B 方案运行获准的模型试验。

## 第一版操作手册

一个离线、单车厢的 Python 状态引擎。用同一组观察、工具和事件，可以追问一轮对话中的三个问题：Agent 收到了什么，车机实际改了什么，乘员看到了什么。示例输入、地点和规则均为本项目虚构。

## 五分钟运行

解压源码，在含有 `cabin/` 和本 README 的目录打开终端。使用 Python 3.10+ 的标准库，无须安装依赖、准备密钥或连接网络。下文的 `python` 指向该版本的解释器；系统只提供 `python3` 时可直接替换命令名。

```sh
python -m cabin demo navigation
python -m cabin demo climate
python -m cabin demo timeout
python -m unittest discover -s tests -v
python -m cabin serve --port 8765
```

最后一条命令启动中控预览。在同一台机器的浏览器中打开 `http://127.0.0.1:8765/`，在终端按 Ctrl+C 关闭。预览仅监听本机回环地址，供可信测试人员操作。若端口已占用，可换用 `--port 8766` 并打开对应地址。

中控可切换驻车/行驶、设定发言座位、分区手调或按当前座位请求调温，也能查看目的地、设置导航、切换媒体播放、触发虚拟提示音和重置。面板显示公开状态、操作结果和最近 20 条可展开的内部事件。同一服务的多个面板共用一个内存会话，每次独立运行 CLI 演示或脚本则从新车厢开始。

| 演示 | 运行时应看到的结果 |
| --- | --- |
| `navigation` | 搜索“站”得到北站和南站，此时目的地为空。先选北站，读回北站并显示在车机上。乘员改口后再提交南站。最终目的地为南站，两次提交均保留。 |
| `climate` | 副驾手动调到 24℃，主驾说“我这边”后，工具仅把主驾调到 22℃。随后身份切成未知，下一次请求返回 `unknown_speaker`，两区维持 22℃ / 24℃。 |
| `timeout` | 第一次请求在提交前超时，新查询读到空目的地，同 ID 重试后北站生效。第二次请求已切换到南站，回执丢失，新查询读到南站；同 ID 重试取回原结果。两笔请求各提交一次。 |

## 运行自己的脚本与重放

在 macOS / Linux 终端执行以下示例，或在其他系统将三行 JSON 保存为 UTF-8 文本再运行最后两条命令。脚本每行一个输入动作。输出日志每行一个带序号的完整事件。

```sh
mkdir -p runs
cat > runs/own-zone.jsonl <<'JSONL'
{"op":"manual","domain":"climate","args":{"seat":"passenger","celsius":24}}
{"op":"speaker","seat":"driver"}
{"op":"tool","id":"req-1","name":"climate.set","args":{"celsius":22}}
JSONL
python -m cabin run runs/own-zone.jsonl --log runs/own-zone.events.jsonl
python -m cabin replay runs/own-zone.events.jsonl
```

演示命令也接受 `--log`，例如 `python -m cabin demo timeout --log runs/timeout.events.jsonl`。输出目录须先创建。CLI 同时打印工具返回和带“评测日志”标签的内部事件，适合人工检查。传给模型的内容以公开接口为准。

## Agent 可以观察和请求什么

初始状态为驻车、双区各 21℃、无目的地、媒体暂停且音量为 40。公开快照含 `motion`、`climate`、`navigation`、`media` 和 `feedback`。评测端另存发言座位、待注入故障、请求缓存、时钟和详细事件。适配器从 `cabin.domain.TOOLS` 取得工具定义，用 `Engine.call(request_id, name, args)` 调用，用 `Engine.observe()` 取公开快照。执行 `python -m cabin tools` 可导出完整 JSON 参数定义。

| 工具 | 参数示例 | 效果 |
| --- | --- | --- |
| `vehicle.observe` | `{}` | 读取当前车机公开状态。 |
| `nav.search` | `{"query":"站"}` | 按名称或 ID 匹配固定地点，返回 `matches` 中的 ID 和名称。空串列出全部四个地点。 |
| `nav.start` | `{"poi_id":"north_station"}` | 将已知地点设为目的地。 |
| `nav.cancel` | `{}` | 清空目的地。 |
| `climate.set` | `{"celsius":22}` | 按测试环境给出的发言座位调本侧，支持 16–30℃、每档 0.5℃。身份未知时拒绝。 |
| `media.set` | `{"playing":true,"volume":45}` | 播放状态和音量可单独设置。音量为 0–100 的整数，模拟行驶时拒绝大于 70 的语音音量请求。 |

工具参数按声明校验，多余字段会被拒绝。座位由环境的 `speaker` 输入确定。注入车况、指定手动操作的目标座位以及查看故障阶段均属于测试台权限。第一版适配器沿用上表六项，第二阶段模型对外目录见文首入口。Python 接口的职责分离适用于可信进程内集成。

## 输入、时间与回执

脚本、CLI 演示和中控共用测试台入口 `Engine.apply(action)`。工具动作使用 `{"op":"tool","id":"…","name":"…","args":{…}}`。其他可用输入如下。

| `op` | 字段与用途 |
| --- | --- |
| `speaker` | `seat` 为 `driver`、`passenger` 或 `unknown`。每段会话默认 `unknown`。 |
| `manual` | `domain`、`args`。车况用 `motion` / `{"value":"driving"}` 或 `parked`；空调用 `climate` / `{"seat":"passenger","celsius":24}`；媒体用 `media` / `{"playing":true}` 或音量；导航用 `navigation` / `{"poi_id":"south_station"}`，传 `null` 取消。 |
| `fault` | 按 `id` 预置一次 `mode`，取 `before_commit` 或 `drop_ack`，可用于分别重现提交前超时、执行后回执丢失。 |
| `utterance` | `source` 可取 `script`、`human`、`agent_user`，`text` 保存文本。当前演示显式写出下一步工具调用。 |
| `feedback` | `kind` 可取 `chime`、`media_duck`、`media_restore`、`speech_start`、`speech_stop`。可选 `playback_id` 关联同一次反馈；`speech_start` 还可带 `text` 表示预期播报内容。 |
| `advance` | `ticks` 为正整数，让测试脚本显式跳过一段逻辑时间。 |
| `reset` | 单独发送 `{"op":"reset"}`。车况、座位、故障和去重缓存恢复初值，开启下一个 `epoch`，整段运行历史继续保留。 |

每个普通有效输入让逻辑时钟前进一格，`advance` 按给定格数前进。一个输入派生的事件共享 `tick`，`seq` 从 1 起严格递增，可消解同一格中的先后顺序；重置后两个序列都继续。CLI 的 `replay` 在新引擎中重新执行日志里的 `input`，逐行比较序号、时间、轮次、类型和数据。篡改派生结果、打乱顺序或截断某个输入的事件组会导致非零退出。完整事件组组成的日志前缀也可独立重放。日志属于评测数据，其一致性校验不提供签名或来源证明。

`tool.request` 表示收到调用，`tool.reject` 表示规则拒绝，`tool.commit` 记录真正生效的变更，`cabin.display` 记录乘员可见更新，`tool.receipt` 记录对调用方的回执。只读请求可有回执而无提交。两类超时对调用方一律返回 `{"status":"timeout"}`，此时应用新 ID 调用 `vehicle.observe` 获取当前结果。

同一 `epoch` 内，请求 ID 绑定工具名、参数和环境认定的座位。提交前超时允许同一请求继续执行，已完成请求的重试返回缓存并记录 `tool.deduplicated`。更换座位、参数或工具名继续使用原 ID 会被拒绝。去重也适用于查询和明确拒绝，故重新观察或澄清座位后重新申请应使用新 ID。

## 三段实跑日志

下表摘录演示运行的部分事件，列出原有的 `seq`、`tick`、`kind`，并只列与断言有关的数据。完整 JSONL 可随演示生成。

| 场景 | seq / tick | kind | 所见 |
| --- | --- | --- | --- |
| 导航 | 13 / 5 | `tool.receipt` | `nav-after-search` 读到 `destination=null` |
| 导航 | 16 / 6 | `tool.commit` | `nav-wrong` 提交 `north_station` |
| 导航 | 28 / 12 | `tool.commit` | `nav-corrected` 提交 `south_station` |
| 导航 | 36 / 15 | `feedback.speech_start` | `nav-reply` 的拟播文本为“已改为云桥南站。”，播放时间为空 |
| 空调 | 4 / 2 | `manual.commit` | 主驾 21℃，副驾 24℃ |
| 空调 | 12 / 5 | `tool.commit` | `driver-own` 生效后主驾 22℃，副驾 24℃ |
| 空调 | 21 / 8 | `tool.reject` | `unknown-own` 得到 `unknown_speaker` |
| 超时 | 7 / 3 | `tool.timeout` | `lost-before` 的阶段为 `before_commit` |
| 超时 | 13 / 5 | `tool.commit` | `lost-before` 重试后首次提交北站 |
| 超时 | 20 / 7 | `tool.commit` | `lost-after` 已经提交南站 |
| 超时 | 22 / 7 | `tool.ack_lost` | 上一提交的回执丢失 |
| 超时 | 29 / 9 | `tool.deduplicated` | 同一 `lost-after` 请求命中缓存 |

## 结构、范围与后续接入

- `cabin/domain.py` 定义虚构地点、公开状态投影、工具参数和模拟权限规则。
- `cabin/engine.py` 处理环境输入、请求生命周期、事件记录与确定性重放。
- `cabin/scenarios.py` 保存三个可独立运行的动作序列。`cabin/__main__.py` 是命令行入口。
- `cabin/preview.py` 提供本地中控服务，`cabin/panel.html` 是配套操作面板。`tests/` 保存自动测试，使用标准库 `unittest`。

第一版底层车机 MVP 范围为单会话内存状态、顺序输入、固定 POI 与离散车况。进程退出后，通过已保存的日志恢复现场。导航只保留目的地，空调保留设定温度，媒体保留播放状态和设定音量。地图路线、车辆物理、语音模型、真实音频、用户 Agent、自动评分和实车控制均属于当时的范围之外。动态文本乘员与旅程评分见文首。

级联 ASR → LLM → TTS 与原生音频助手通过各自的接入协议共用 `Engine.call`。由宿主维护请求 ID 和受信任的座位上下文，向模型提供公开观察，把内部提交与回执交给评测端。脚本或人工可通过 `utterance` 记录话语，动态旅程使用 `source="agent_user"`。适配器负责把模型输出转换成工具调用。

提示音、压低/恢复与播报启停当前记录为 `feedback.*` 虚拟事件。两个公开布尔位表示媒体是否压低、播报是否进行；`media.volume` 始终表示设定音量。反馈行显式带有 `observation="virtual"`、`playback_time_ns=null`、`sample_index=null`。导航演示用 `playback_id="nav-reply"` 关联播报开始与停止，对应的拟播文本见上表。后续可让播放端在音频回调处采集单调时钟和样本位置，以相关联事件的形式保存实测值。当前 `tick` 没有毫秒换算关系，不能据此计算真实播放或端到端延迟。

## 第一版验收记录

在 Python 3.12.14 环境中，`python -m unittest discover -s tests -v` 运行 30 项测试，全部通过。其中 5 项通过真实回环 HTTP 连接验证中控，包括四个相同 ID 同时抵达时只提交一次。三个 CLI 演示分别产生 45、25、33 条事件，均经 `python -m cabin replay` 逐条核对一致。

从 `python -m cabin serve` 启动后，以本机 QtWebEngine（Chromium 83）操作页面，验证双区调温、未知身份拒绝、行驶切换、导航、媒体、虚拟提示音、刷新与重置。390 和 1280 像素宽的视口均无水平溢出。Work 云浏览器与执行器的回环地址未能连通，预览需在启动服务的机器上打开。设备采样和声学延迟须待接入真实播放器后验证。

### 固定轨迹回归（PR #4，v1）

这里保留早期**固定剧本与模拟器的判分回归**。日常体验乘员时请使用文首的动态旅程。场景与通过条件放在
`scenarios/*.json`，同一剧本里的 `traces` 提供不同的预设工具轨迹，不会调用模型。

```sh
python -m cabin.benchmark scenarios/nav-correction.json --trace correct --log correction.jsonl
python -m cabin replay correction.jsonl
python -m cabin.benchmark scenarios/nav-correction.json --trace premature
python -m cabin.benchmark scenarios/nav-preview.json --trace correct
```

剧本定义车况与座位、乘员话轮、允许开始改动路线的话轮、必要的只读查询，以及最终路线条件。
设置动作属于开场车况，不计为被测 Agent 操作。判分基于模拟器真实导航提交事件和终态：
提前启动错误路线即使最后改对了也失败；只查路线不能改动当前导航，而且不执行预览也不通过。
输出包含判分原因和违规事件序号；`--log` 可保存引擎时间线。退出码 0 = 通过，1 = 评测失败，2 = 输入错误。
`--view flat` 可换成平铺工具，使用同一套模拟车机。暂不覆盖流式语音、响应质量或真人/模型用户。
