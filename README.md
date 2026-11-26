# 车载语音 Agent · 车机模拟器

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

工具参数按声明校验，多余字段会被拒绝。座位由环境的 `speaker` 输入确定。注入车况、指定手动操作的目标座位以及查看故障阶段均属于测试台权限。未来向模型注册工具时，只注册上表六项，并传递公开结果。Python 接口的职责分离适用于可信进程内集成。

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

MVP 范围为单会话内存状态、顺序输入、固定 POI 与离散车况。进程退出后，通过已保存的日志恢复现场。导航只保留目的地，空调保留设定温度，媒体保留播放状态和设定音量。地图路线、车辆物理、语音模型、真实音频、用户 Agent、自动评分和实车控制都在本版范围之外。

级联 ASR → LLM → TTS 和原生实时模型可以各写一层薄适配器，共用同一个 `Engine.call` 协议。由宿主维护请求 ID 和受信任的座位上下文，向模型提供公开观察，把内部提交与回执交给评测端。脚本或人工可先通过 `utterance` 记录话语，将来用户 Agent 可复用 `source="agent_user"`。适配器负责把模型输出转换成工具调用。

提示音、压低/恢复与播报启停当前记录为 `feedback.*` 虚拟事件。两个公开布尔位表示媒体是否压低、播报是否进行；`media.volume` 始终表示设定音量。反馈行显式带有 `observation="virtual"`、`playback_time_ns=null`、`sample_index=null`。导航演示用 `playback_id="nav-reply"` 关联播报开始与停止，对应的拟播文本见上表。后续可让播放端在音频回调处采集单调时钟和样本位置，以相关联事件的形式保存实测值。当前 `tick` 没有毫秒换算关系，不能据此计算真实播放或端到端延迟。

## 本次验收记录

在 Python 3.12.14 环境中，`python -m unittest discover -s tests -v` 运行 30 项测试，全部通过。其中 5 项通过真实回环 HTTP 连接验证中控，包括四个相同 ID 同时抵达时只提交一次。三个 CLI 演示分别产生 45、25、33 条事件，均经 `python -m cabin replay` 逐条核对一致。

从 `python -m cabin serve` 启动后，以本机 QtWebEngine（Chromium 83）操作页面，验证双区调温、未知身份拒绝、行驶切换、导航、媒体、虚拟提示音、刷新与重置。390 和 1280 像素宽的视口均无水平溢出。Work 云浏览器与执行器的回环地址未能连通，预览需在启动服务的机器上打开。设备采样和声学延迟须待接入真实播放器后验证。
