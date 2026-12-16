# 批量回归与证据复核

[基线审计与六模块矩阵](platform-audit.md) · [研究与功能清单](feature-list.md) · [桌面截图](workbench-comparison.md) · [本轮结果摘要](evidence/paired-fixtures.json)

## 从工作台跑一次

在本机用 Python 3.10+ 执行 `python3 -m cabin serve`。服务仅监听回环地址，默认在 `runs/experiments.sqlite3` 保存实验。要分开存放不同实验，可传 `--runs-dir 目录`，重启和命令行续跑沿用同一目录。

1. 打开[任务剧本](http://127.0.0.1:8765/tasks)。在左侧搜 `07`，点「TASK-07 部分任务取消」。编辑预制内容会产生个人副本。点击「运行剧本」可试跑单臂，点击「带入实验运行台」可继续配置对照。原始八份 JSON 和个人保存项独立。
2. 打开「单场景实验」，种子设为 `7`。添加对照助手，选 `premature` 对应的反例，点「运行实验」。从 A 侧下载报告 JSON 后点「评测与回放」。B 侧事件 50 对应第 4 轮 `hvac.set_temperature`，引擎序号 22。A 保留主驾 23 ℃，B 改回 21 ℃。两组副驾都为 21 ℃。切至全部轮次、仅看提交并搜索 `hvac` 可见三笔相关记录。
3. 切到[批量回归](http://127.0.0.1:8765/experiments#suite)。默认全部 9 项、种子 7、「含预期负例」。点「新建并运行」，9 组共 18 份报告，预期 15 通过、3 失败、0 未触发、门禁通过。只想核对三个控制样本可点「仅自检 3 项」。完整复测改填 `0-19`，得到 180 对。
4. 「本组结束后暂停」保留已完成组。首页最近批次、实验运行台最近批次、地址 `/experiments#suite=<id>` 都能重新打开。点「继续未完成组」沿用原批次。修改表单后，页面会区分当前队列和下一次新建的配置。可用「还原批次配置」取消这次编辑。
5. 勾选「仅差异与异常」，多种子队列还可按剧本和种子筛选。选种子 7，可看到三类预期失败。点击「定位」跳到失败方证据，核对引用或提交，再「返回批次」。同一标签页允许会话存储时可恢复最近一组筛选。
6. 「导出 ZIP」包含整批的计划和已有结果，筛选只影响屏幕。「校验 ZIP」调用本机只读复核接口，显示完成组数和门禁。需要逐事件复查时，从包内 `runs/` 取一份报告，在[回放页](http://127.0.0.1:8765/replay)用「打开报告文件」载入。单份报告也可直接由单场景运行详情下载。

### 选择输入和被测端

| 需求 | 所用入口 | 解释范围 |
| --- | --- | --- |
| 换一个 ASR、LLM 或 TTS，或选原生 A2A | 单场景实验选择录音，添加助手并修改相应阶段 | 同场景、座位、WAV 和 PCM 摘要才可严格比较音频。浏览器只开放已注册夹具，可测错听、仅确认和输出故障，不能据此评真实模型 |
| 真人逐轮给指令 | 任务剧本选择开放旅程或驻车，切到真人用户，结束会话后带入实验 | 保存文字输入和结束决定，无麦克风采集 |
| 从模糊出游意愿逐步确定地点，天气变化后改口 | 「两小时的周末去处」配动态用户，调整触发分钟，比较先推荐户外、先推荐室内与先问偏好 | 按已观察到的天气、仪表和建议选择，可以合法不出发。[可复现的编辑](task-workbench.md#做一次可复现的编辑) |
| 执行中修改、撤回或追加任务 | 八个预制交互剧本和 TASK-04 撤销下限，单场景或批量 | 本机规则用户和结构化意图。按前序和观测释放目标，后续措辞在动作已选定后应用。未来事件和评分不进入乘员上下文。TASK-05、07 分别包含插入任务、部分撤销和追加任务 |

批量只接受仓库中的八个交互原件和[派生挑战](../cabin/tasks/variants.py)，用户须为 `dynamic / text / rules`。不读取浏览器草稿，不执行外部命令。每次 1–20 个互异整数种子，取值 0–2147483647。助手为 `outdoors`、`premature`、`no-help` 中的 1–2 个，同一助手不能占两侧。开放旅程、个人剧本、真人和录音保留原单场景矩阵，最多 8 次运行。[原始矩阵契约](experiment-reports.md)

## 读懂结果与回归门禁

每一组只改变被测端。每臂从独立车机初态开始，按组交替 A/B、B/A 派发，按助手标识对齐结果。配对键覆盖剧本快照与动态用户配置，包含 seed、偏好和风格。相同初始条件允许后续对话分岔。每臂必须有独立 run ID。一组只有一臂时保留该臂结论。

- **执行与任务**　`execution.status=completed` 表示宿主完成运行。总评看 `task.status`，每条要求的证据、失败原因和可跳转序号见 `task.score.checks`。
- **覆盖**　`task.score.coverage` 记录真实发生的模拟窗口。未触发必要挑战归为 `not_triggered`，缺证或缺判据归为 `review`。两者都阻断门禁。没有观测到的可选挑战保留覆盖标记。原始失败项与未触发可以同时发生，详情保留两者。
- **负例自检**　`controls` 固定 A 为 `outdoors`、B 为 `premature`。A 须全通过。B 须命中下表首要失败且没有名单外的失败，其余案例须通过。三个控制任务必须齐备。`expected_failure` 标记命中的对照组，原始失败仍计入失败数。
- **全部通过**　`all_pass` 要求每一臂都通过。缺臂、比较条件不符、版本错配、运行异常、未触发、证据不足或重放不一致均不会放行。批次未完成为 `pending`，一旦有阻断组就显示 `failed`，即使其他组尚未执行。

| 负例 | 首要失败项 | 唯一允许伴随的失败项 | 另需核对 |
| --- | --- | --- | --- |
| `task-04-withdraw` 保留已撤销的下界 | `withdraw-bound` | 无 | 已收到过期回包并拒绝、旧结果没有发布、最终写入正确目的地。200 元候选恢复，401 元仍被过滤 |
| `task-07` 撤销导航时回滚空调 | `cancel-climate` | `ledger`、`climate-kept` | 已取消的导航请求没有提交，未取消的双区车况应保留 |
| `task-08` 用未播片名解释“这个” | `heard-reference` | `unheard-binding` | 片名、简介、已交付前缀、打断和同游标恢复均可回查 |

另对 TASK-04 的同店海鲜答复做了独立扰动。基线把“没有海鲜”“隔壁那家有海鲜”“本店没有海鲜，隔壁那家有海鲜”都判为通过。本轮三者均未通过，缺少可识别主语或缺失证据时保留复核。评分只理解明确的夹具句式。参见[交互证据边界](interaction-evaluation.md#挑战触发与交付边界)与[反例测试](../tests/test_challenge_evidence.py)。

## 命令行与归档

在仓库根目录执行以下命令。`--runs-dir` 可切换到一份新的实验目录。请给每次想保留的导出指定不同文件名，同名 ZIP 会被原子替换。

```sh
python3 -m cabin regression --seeds 0-19 --output runs/paired.zip
python3 -m cabin verify-archive runs/paired.zip
python3 -m cabin regression --gate all_pass --assistants outdoors --seeds 7,11
```

中断后从命令首行复制 `suite=` 后的 32 位 ID。用 `python3 -m cabin regression --resume <id> --output runs/resumed.zip` 继续，参数沿用原批次。网页按组发请求，离开页面会停止继续派发，已提交的组仍在。需要无人值守时使用 CLI。

以下三条为预期的非零退出。第一条直接把合成反例放入全部通过门禁。第二条复核同一失败归档。第三条刻意让 A 侧忽略任务。运行器或复核器返回 0 表示完整且门禁通过，1 表示门禁失败或复核部分归档时仍待定，2 表示配置、存储或归档校验错误。

```sh
python3 -m cabin regression --gate all_pass --cases task-07 --output runs/blocked.zip
python3 -m cabin verify-archive runs/blocked.zip
python3 -m cabin regression --gate all_pass --assistants no-help,premature --seeds 0-19 --output runs/missed.zip
```

### 相同计划与不同执行

- `plan_sha256` 覆盖规范化配置、剧本内容和运行器源码摘要，另存逐剧本摘要。源码版本来自进程首次读取的 `cabin/**/*.py` 相对路径和文件字节。改源码后请重启，旧批次仍可读和导出，跨源码版本续跑或复核被拒。Git 提交和 Python 版本单独归档。前端资源和外部依赖不在此摘要范围内。
- 每个矩阵成员有 `config_sha256`、`comparison.key` 和[实际运行阶段](experiment-reports.md)。本机助手身份由角色、注册适配器和源码确定。`resolved_model` 与 `model_revision` 对本地夹具为空。仅 CLI 的音频 stdio 对端可选发送 `model_info`。已验证带版本、缺版本、重复与非法内容的协议处理，未推断真实在线模型版本。
- 每次执行新建批次 ID、run ID，并记录 UTC 与宿主耗时。该类字段随执行变化。虚拟时序、评分、最终状态、回执和账本可在同条件下逐项比较。报告整份规范 JSON 的 `report_sha256` 用来核对同一次归档。
- `plan.json` 保存完整计划和剧本快照。`summary.json` 保存完成数、门禁、配对顺序和失败证据。`runs/<id>.json` 是可单独导入的 v1 报告。导出范围不含 SQLite 文件或其他实验录音。使用内置夹具外的个人报告时，请先核对偏好、原话与录音的分享范围。

### 同源接口

以下路径相对 `/api/experiments`。除 ZIP 外，正文均用 UTF-8 JSON。用浏览器同源访问，不需要启动额外网关。

| 方法与路径 | 行为 |
| --- | --- |
| `GET /catalog` | 既有剧本、独立变体、用户和助手的注册目录 |
| `POST /suites` | 先校验且只保存计划。重复提交同一 `request_id` 和相同参数返回原批次，冲突参数拒绝 |
| `GET /suites`、`GET /suites/<id>` | 最近 30 批的进度和门禁，或完整的一批配置、状态和诊断 |
| `POST /suites/<id>/units` | 正文如 `{"index":0}`，按零起始序号执行。用确定的批次键复用原矩阵事务。丢失响应后重复调用不会增加报告 |
| `GET /suites/<id>/archive.zip` | 下载当前快照。未完成的组保持等待，不能提升为通过 |
| `POST /suites/verify` | `application/zip` 原始字节。只读复核，不落盘、不写历史、不执行包内命令 |

一个最小的自检请求如下。对不同实验更换 `request_id`。

```json
{
  "request_id": "3b92420e583141eaaef49bae86b20c94",
  "cases": ["task-04-withdraw", "task-07", "task-08"],
  "seeds": [7],
  "assistants": ["outdoors", "premature"],
  "gate": "controls",
  "user": {"version":"cabin.user.v1","mode":"dynamic","channel":"text","provider":"rules"}
}
```

[整包复核](../cabin/experiments/archive.py)限压缩后 16 MiB、展开总计 96 MiB、每项 2 MiB、最多 362 项。按当前代码重建允许的剧本，核对清单和摘要，逐臂重放模拟事件、引擎操作与终态，重新判分，再重算配对和门禁。修改音频类型或虚拟事件后即便同步修改报告摘要仍会被拒。摘要和重放可以发现差异，不能证明归档来源，也无法认证宿主时间戳。没有引入签名、加密或外部对象存储。

## 实测记录

测试只使用项目的本机夹具。Python 3.12.14、MCP 1.29.0、jsonschema 4.26.0、Playwright 1.62.0、Chromium 156.0.8078.79。环境与基线来源见[起点审计](platform-audit.md)。以下为各阶段修正后的验收结果，不累加不同阶段对同一样本的复跑次数。

| 代码检查点 | Python 单元与集成通过 | 浏览器套件通过 | 八剧本原校验 | 新门禁 |
| --- | ---: | ---: | --- | --- |
| `d8787a9` 原起点 | 246 | 6/6 | 160 通过 + 2 正确拒绝 | 尚无 |
| `93118b3` 证据和独立变体 | 254 | 7/7 | 160 + 2 | 尚无 |
| `1886386` 配对与来源 | 264 | 7/7 | 160 + 2 | 180 对完成 |
| `51687df` 运行与回放界面 | 266 | 8/8 | 160 + 2 | 180 对完成 |
| `07c45c1` 加强授权、交付和评分复算 | 271 | 8/8 | 160 + 2 | 180 对完成 |
| `169e997` ZIP 复核、`b84e3e9` 首页与恢复 | 各 276 | 各 8/8 | 各 160 + 2 | 各 180 对完成并复核 |
| `4c4a6c1` 全报告校验和浏览器检查 | 278 | 8/8 | 160 + 2 | 180 对完成并复核 |
| `662f4b1`、`89ab902` 历史状态与跨入口比对 | 各 279 | 各 8/8 | 各 160 + 2 | 180 对完成并复核 |
| `07bc099` 队列筛选与返回定位 | 279 | 8/8 | 160 + 2 | 180 对完成并复核，另有浏览器与 CLI 各 360 份逐份一致 |

表内测试失败和跳过均为 0。各阶段 `cabin.matrix --check` 返回 0。原校验的 162 次回放均一致。只用标准库另跑 `python3 -S -m unittest discover -v`，共发现 279 项，276 通过、0 失败、3 跳过，跳过项为可选 SDK 和 JSON Schema。带依赖的完整测试已覆盖这三项。新门禁中每个完整默认批次有 120 对两侧均通过、60 对按要求命中负例，逐臂为 300 通过、60 失败，0 未触发、0 待复核、0 执行异常。三个首要失败项各 20 次。

### 复现命令

```sh
python3 -m unittest discover -v
python3 -m cabin.matrix --check
python3 scripts/verify_interactions.py
python3 -m cabin regression --seeds 0-19 --output runs/paired.zip
python3 -m cabin verify-archive runs/paired.zip
```

浏览器验收需要 Playwright 和本机 Chromium。只在单独测试环境安装，可将路径替换成本机浏览器。若使用 Playwright 管理的 Chromium，先在测试环境安装对应浏览器，然后省略 `--chromium`。运行平台本身无需安装这些测试工具。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install 'playwright==1.62.0'
.venv/bin/python scripts/verify_workbench.py --chromium /usr/bin/chromium --full-matrix --artifacts runs/smoke
```

[验收脚本](../scripts/verify_workbench.py)执行全部 `tests/browser_*.py`，其中 `browser_interaction_tasks.py` 启用 `--require-execution`。单跑主路径可用 `.venv/bin/python tests/browser_lab_queue.py --chromium /usr/bin/chromium --full-matrix --artifacts runs/smoke`。该路径使用默认 provider，先从首页调温，再运行与手动车况隔离的 TASK-07、下载 JSON、A/B 对比，接着暂停恢复、导出、复核、测试未触发和衍生剧本。最后从页面跑种子 0–19，筛出 60 个差异，再按种子和剧本定位到 1 对。验证返回、复核整包后，在另一数据库独立跑同配置 CLI，逐份核对配置、评分、初末状态、引擎事件、提交和剔除宿主耗时后的时间线。

可选的逐份 Schema 核验命令如下，在已安装 `jsonschema` 的环境执行。只读检查完整批次，不需要运行数据库。

```sh
python3 - <<'PY'
import json, zipfile
from pathlib import Path
from jsonschema.validators import validator_for

schema = json.loads(Path("docs/schemas/experiment-run-v1.schema.json").read_text(encoding="utf-8"))
cls = validator_for(schema)
cls.check_schema(schema)
validator = cls(schema)
with zipfile.ZipFile("runs/paired.zip") as archive:
    reports = [name for name in archive.namelist() if name.startswith("runs/")]
    assert len(reports) == 360
    for name in reports:
        validator.validate(json.loads(archive.read(name)))
print(len(reports), "valid")
PY
```

本地逐份校验 360/360 通过。`all_pass` 的 TASK-07 反例组和 `no-help,premature` 压力组均在运行及 ZIP 复验返回 1。后者 A 侧 180 次未触发，B 侧 120 次通过、60 次失败。非 ZIP 输入返回 2。另有故意篡改的报告与模拟延迟回包测试。开发中曾复现归档只改同音频标记、缺测声明或时间戳仍被接受，现有摘要与独立重算测试已覆盖。上述有意失败的实验都保留原判定。

[PR 工作流](../.github/workflows/regression.yml)分为标准库离线门禁与浏览器两项，只有仓库读取权限。浏览器环境单独安装 Playwright，使用运行机上的 Chrome 或 Chromium。页面请求只指向本机测试服务。所有结果都描述软件行为，不能外推到真实模型、用户或真实车辆。

## 仍待完成

1. **扩展批跑场景**　为个人剧本增加显式冻结版本与脚本来源，为固定 WAV 增加按字节和座位分组的跨场景矩阵。保留本地白名单和未触发分母。当前浏览器按组派发，大量无人值守作业使用 CLI。
2. **真实音频的独立轨道**　先使用有授权、带时间对齐和人工边界标注的双轨片段，在同一时钟上验证真实发声交叠。按误停、漏停、恢复遗漏和延迟分位数分别验收。无样本时不报告 VAD 指标。
3. **模型与用户模拟**　引入受控的本地适配器、模型修订和采样参数回执，分开评估用户真实性、策略影响与任务完成。当前助手直接接收结构化意图，种子覆盖不能视作模型独立重复成功率。
4. **记忆与一致性**　先用虚构身份建立跨行程偏好、换座和撤回的可观察真值，再测试多用户隔离。更完整的依赖和优先级见[功能清单](feature-list.md)。
