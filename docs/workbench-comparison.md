# 座舱实验台 · 界面与操作对照

以下是浏览器从仓库实际启动服务后截取的 1440 × 960 画面。改造前为 [d8787a9](https://github.com/hrt666/voice-cockpit-sim/commit/d8787a9c413f27ca63fb45f1a3157097bd1764ca)，改造后为 [07bc099](https://github.com/hrt666/voice-cockpit-sim/commit/07bc0994341b23c49253a0e32c51dc7f0b27c95c)。使用同一套 TASK-07，种子 7，A 选 `outdoors`，B 选 `premature`。两次从各自的新服务开始，ID、时间戳与宿主耗时自然不同。点图查看原尺寸。

| 改造前 | 改造后 |
| --- | --- |
| [![旧座舱首页](images/lab/before-home.png)](images/lab/before-home.png) | [![座舱控制台与进入评测的入口](images/lab/after-home.png)](images/lab/after-home.png) |
| [![旧版预制任务和试跑](images/lab/before-config.png)](images/lab/before-config.png) | [![可检索的预制剧本、衍生挑战、我的剧本与运行参数](images/lab/after-config.png)](images/lab/after-config.png) |
| [![旧版实验设置](images/lab/before-experiments.png)](images/lab/before-experiments.png) | [![模型与用户配置，同屏检查两臂](images/lab/after-experiments.png)](images/lab/after-experiments.png) |
| [![旧版运行详情](images/lab/before-results.png)](images/lab/before-results.png) | [![两臂执行与任务结果、提交和版本](images/lab/after-results.png)](images/lab/after-results.png) |
| [![旧版对照回放](images/lab/before-replay.png)](images/lab/before-replay.png) | [![按判据定位失败、终态差异和时间线筛选](images/lab/after-replay.png)](images/lab/after-replay.png) |

## 找到一笔不该发生的车机写入

在空运行目录启动 `python3 -m cabin serve`，从[评测与回放](http://127.0.0.1:8765/replay)点「打开报告文件」，依次选择仓库里的 [task-07-A.json](evidence/task-07-A.json) 和 [task-07-B.json](evidence/task-07-B.json) 一次打开。两份报告来自同一个浏览器批次，另行执行的单场景截图具有相同业务结果。点 B 侧「事件 50」可跳到第 4 轮的引擎提交 22，主驾从 23 ℃ 调回 21 ℃，副驾温度不变。实测在空数据库导入前后依然为 0 条历史，不要求访问最初的运行机器。

![导入两份仓库样例，键盘焦点定位到 B 侧第 50 条事件和温度前后值](images/lab/import.png)

## 核对已完成的批次

批次的进度、门禁和每一次任务结果分开显示。下图是 8 份原剧本和撤销价格下限挑战，各 1 个种子、两名助手。门禁要求在三个指定位置准确拒绝反例，表格仍保留实际的失败结果。

![九组对照与三处失败事件](images/lab/queue.png)

下图是同一流程扩展到 20 个种子后，从网页导出再只读复核。只显示种子 7 的三组差异，统计与导出仍覆盖 180 组。浏览器和另一数据库独立生成的 CLI 归档逐份比较，360 份业务证据一致。[可复现命令与边界](regression-lab.md) · [运行摘要](evidence/paired-fixtures.json)

![筛选种子 7，队列仍展示完整批次及复核结果](images/lab/full.png)

从座舱控制台可以回到先前的队列。下图中，1/1 完成的批次漏掉了播放期间的必要输入，门禁失败。9/9 完成的自检批次命中指定负例，门禁通过。手动车况与实验初态分离，控制台的主驾 24 ℃ 没有污染后面的运行。

![最近批次和最近实验的门禁与未触发状态](images/lab/recent.png)

## 交互与布局验收

- 四个原有路径 `/`、`/tasks`、`/experiments`、`/replay` 共用导航。输入框和操作保留原生 HTML 控件，使用中性底色和蓝色选择、焦点、操作提示。通过、待复核、失败都有文字。没有额外前端框架或外部字体请求。
- 从首次 Tab 的跳转链接进入主体，按键选剧本、带入、添加对照、运行、下载、暂停、恢复及跳转到 B 侧事件。回放支持按轮次、类别、关键词筛选和逐项移动焦点。保存的副本、导入的剧本和预制原件分别可找。
- 主路径在 320、390、768、885、1280、1440 像素宽度检查页面、表格区域、剧本库和主要面板的横向溢出。Chromium 实测这些断言均通过，主路径没有未捕获异常、控制台错误、HTTP 失败或外连请求。未覆盖 Safari、Firefox、真实移动设备和屏幕阅读器人工审查。
- 运行 `python3 scripts/verify_workbench.py --chromium /usr/bin/chromium --full-matrix --artifacts runs/smoke` 可复查新界面、测试和下载。工作台只需标准库，浏览器测试另需 Playwright。详见[测试记录](regression-lab.md#实测记录)。
