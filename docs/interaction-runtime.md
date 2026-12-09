# 交互运行时合同

模块 5 从 `04fbf38` 增量开发。交互模式使用离线服务、虚拟时间和合成播报。已有文本旅程和固定 WAV 路径各自保留。以下字段用于模块间对接；实验执行以保存的真实事件为准。

## 输入

外层是模块 3 的 `cabin.task.v1`；可选的 `interaction` 描述乘员刺激和触发窗口。最小表示如下。脚本可以另带验收目标，调度器不读取判分预期。

```json
{
  "version": "cabin.interaction.v1",
  "steps": [
    {"id":"ask","when":{"kind":"start"},"text":"推荐几部高分科幻电影","intent":"movie.search"},
    {"id":"ask_plot","when":{"kind":"speech.segment","scope":"movies","ordinal":1},"text":"这个片子讲了什么？","intent":"movie.detail"},
    {"id":"resume","when":{"kind":"after","step":"ask_plot"},"text":"继续听","intent":"speech.resume"}
  ]
}
```

每步提供唯一 id、用户文本、语义意图，以及可选的 slots、addressee 和 trigger。上例的触发字段是 `when`。支持首步 `start`、上一次输入已处理 `after`、`task.pending`、`task.completed` 与 `speech.segment`。窗口可按 scope、revision、ordinal（从 1 开始）以及虚拟偏移 `delay_ms` 筛选。相同逻辑任务重发时 task_id 不变，revision 单调增加。步骤按作者顺序消费；互相独立的用例允许任意一种有效的输入交错。支持模块 3 的目录规范在边界做一次规范化。

模块 4 在当前可观察窗口产生乘员输入。只有当前步及已经发生的观测进入用户策略；被测助手只接收已产生的乘员输入和公开状态，不能读取未来语句、期望答案、测试断言。输入可带结构化意图/槽位，报告标明合成来源。模块 1 提供离线服务及提交，模块 2 提供有序合成播报分段和停止/恢复游标。模块 5 连接这些接口，不向其他模块文件写入业务实现。

## 时钟和报告

`cabin.interaction.run_interaction(...)` 按确定性虚拟毫秒调度。异步服务按请求版本排队，到期处理时重新核对版本和状态。取消只作用于命中的任务和版本。每次旧请求到期均留下 stale 记录，提交只发生在接受当代结果之后。分段从播放适配器交付后才能写入可指代历史。伪造未来条目、错范围取消和抢先提交可构成失败对照。

在 `cabin.experiment-run.v1.timeline[]` 的标准 order/kind/stage/turn/elapsed_ms/engine_seq/data 上，交互行 `data.virtual_ms` 是虚拟时刻，`data.cause_order` 指向引发它的更早的时间线序号。原有 `elapsed_ms` 仍是宿主耗时。运行输出按事件类型包含：

| kind | data 的关联字段 |
| --- | --- |
| user.utterance | step_id, text, intent, slots, addressee, source, trigger_order, pending, playback |
| task.pending / task.cancelled / task.completed / task.stale / task.status | task_id, scope, revision, request_id；stale 另记 current_revision、reason |
| tool.commit | task_id, revision, request_id, operation, args, 模拟服务提交回执 |
| speech.started / speech.segment / speech.interrupted / speech.resumed / speech.finished | playback_id, scope；交付分段另有 ordinal、item_id、text；打断/恢复另有 cursor |
| reference.resolved / reference.unresolved | step_id, item_id, playback_id, segment_order；未解析则记录 reason |
| interaction.finished | 已实际处理及未触发的输入，提交账本的完整性 |

模块 6 的 `cabin.interaction_evaluation.evaluate_interaction(report)` 是评测入口。模块 5 可在集成分支将原始报告传给它并保存判定。模块 5 不按剧本产生成功判分。所有模拟记录按原 sequence 持久化，重开实验无需重跑。虚拟播放时间不提供声学延迟。
