"""Reconstruct trustworthy event relations, PCM delivery and the simulator ledger."""

from collections import defaultdict
from dataclasses import dataclass, field
from hashlib import sha256


RAW_KINDS = {"speech.started": "playback.start", "speech.segment": "playback.segment_heard",
             "speech.interrupted": "playback.interrupt_ack", "speech.resumed": "playback.resume",
             "speech.finished": "playback.complete"}
PLAYBACK_PROGRESS = frozenset(RAW_KINDS.values()) | {"playback.pcm_consumed"}


@dataclass(frozen=True)
class Event:
    """One host-observed event with a reference back into the experiment timeline."""

    order: int
    kind: str
    turn: int | None
    data: dict
    engine_seq: int | None = None


@dataclass
class Finding:
    id: str
    label: str
    status: str
    reason: str
    orders: list[int] = field(default_factory=list)

    def export(self):
        return {"id": self.id, "label": self.label, "status": self.status,
                "reason": self.reason, "orders": self.orders}


class Checks:
    """One result per invariant. A witnessed violation survives later good events."""

    rank = {"passed": 0, "insufficient": 1, "failed": 2}

    def __init__(self):
        self.findings = {}

    def add(self, key, label, status, reason, *events):
        orders = list(dict.fromkeys(event.order for event in events if event is not None))
        current = self.findings.get(key)
        if current is None or self.rank[status] > self.rank[current.status]:
            self.findings[key] = Finding(key, label, status, reason, orders)

    def export(self, case_id):
        verdict = max((row.status for row in self.findings.values()),
                      key=self.rank.get, default="insufficient")
        return {"schema": "cabin.interaction-evaluation.v1", "case_id": case_id, "status": verdict,
                "checks": [row.export() for row in self.findings.values()]}


def _events(report, checks):
    events = []
    last = 0
    timeline = report.get("timeline")
    if not isinstance(timeline, list) or not timeline:
        checks.add("timeline", "宿主事件顺序", "insufficient", "没有采集有序的运行时间线。")
        return events
    for row in timeline:
        if not isinstance(row, dict):
            break
        order, kind, data = row.get("order"), row.get("kind"), row.get("data")
        if type(order) is not int or order <= last or not isinstance(kind, str) or not isinstance(data, dict):
            break
        events.append(Event(order, kind, row.get("turn"), data, row.get("engine_seq")))
        last = order
    if len(events) != len(timeline):
        checks.add("timeline", "宿主事件顺序", "insufficient", "事件字段缺失、序号重复或乱序，无法核对因果关系。")
    return events

class Trace:
    def __init__(self, events, checks):
        self.events = events
        self.by_order = {event.order: event for event in events}
        self.by_kind = defaultdict(list)
        self.inputs = {}
        self.origin = {}
        previous_ms = None
        previous_user = None
        for event in events:
            self.by_kind[event.kind].append(event)
            data = event.data
            if "virtual_ms" in data:
                ms = data["virtual_ms"]
                if type(ms) not in (int, float) or ms < 0 or (previous_ms is not None and ms < previous_ms):
                    checks.add("clock", "虚拟事件时间", "insufficient", "虚拟时刻无效或在同一运行中倒退。", event)
                else:
                    previous_ms = ms
            cause = data.get("cause_order")
            parent = self.earlier(event, cause)
            if cause is not None and parent is None:
                checks.add("causality", "事件因果关系", "insufficient", "原因序号没有指向这次运行中更早的事件。", event)
            if event.kind == "user.utterance":
                if type(event.turn) is not int or event.turn < 1:
                    checks.add("turns", "真实乘员输入边界", "insufficient", "乘员刺激没有独立轮次标识。", event)
                elif previous_user and type(previous_user.turn) is int and event.turn <= previous_user.turn:
                    checks.add("turns", "真实乘员输入边界", "failed", "同一轮或倒退的轮次被冒充为新的打断输入。", previous_user, event)
                if event.data.get("source") == "assistant":
                    checks.add("turns", "真实乘员输入边界", "failed", "助手生成的内容被标记为乘员刺激。", event)
                if not event.data.get("source"):
                    checks.add("turns", "真实乘员输入边界", "insufficient", "乘员刺激缺少来源。", event)
                previous_user = event
                step = data.get("step_id")
                if isinstance(step, str) and step:
                    if step in self.inputs:
                        checks.add("inputs", "乘员输入", "failed", "同一输入步骤被重复交付。", self.inputs[step], event)
                    self.inputs[step] = event
                self.origin[event.order] = event
            elif parent and parent.order in self.origin:
                self.origin[event.order] = self.origin[parent.order]
        self.marker_fixture = any(e.data.get("speech_source") == "synthetic_marker_pcm"
                                  for e in self.by_kind["interaction.started"])
        self.with_adapter = self.marker_fixture or bool(self.by_kind["playback.start"])

    def earlier(self, event, order):
        return self.by_order.get(order) if type(order) is int and order < event.order else None



def _plans(interaction):
    return {s["id"]: s for s in interaction.get("intents", interaction.get("steps", []))
            if isinstance(s, dict) and isinstance(s.get("id"), str)}


def _actions(step, event):
    """The actual option determines the permitted operations for a variant step."""
    if not isinstance(step, dict) or event is None:
        return []
    options = step.get("options", [])
    index = event.data.get("option_index")
    if index is not None:
        if type(index) is not int or not 0 <= index < len(options):
            return []
        return options[index].get("actions", [])
    for option in options:
        if option.get("text") == event.data.get("text"):
            return option.get("actions", [])
    actual = event.data.get("actions")
    if actual is None and isinstance(event.data.get("slots"), dict):
        actual = event.data["slots"].get("actions")
    if isinstance(actual, list) and any(actual == o.get("actions") for o in options):
        return actual
    if options and all(o.get("actions") == options[0].get("actions") for o in options):
        return options[0].get("actions", [])
    return []


def _fixture_input(step, event, style, checks):
    """An option number alone cannot authorize an unrelated instruction."""
    from .interaction.assistant import public_actions
    from .journey.dialogue import Move
    from .users.passengers import style_text

    data, options = event.data, step.get("options", [])
    index = data.get("option_index")
    if index is None or not isinstance(data.get("slots"), dict) or "actions" not in data or "text" not in data:
        checks.add("inputs", "乘员输入", "insufficient", "合成乘员缺少实际选项、话语或意图记录。", event)
        return
    if type(index) is not int or not 0 <= index < len(options):
        checks.add("inputs", "乘员输入", "failed", "乘员选项不存在于这一步的剧本快照。", event)
        return
    choice = options[index]
    expected = public_actions(choice["actions"])
    # Earlier reports did not style interaction utterances. Both renderings
    # carry exactly the same action, and no free-form style text authorizes it.
    phrases = {choice["text"]}
    if event.turn != 1 and step.get("addressee") == "assistant":
        phrases.add(style_text(style, Move(choice["text"], "speak")).text)
    if (data["actions"] != expected or data["slots"].get("actions") != expected
            or data["text"] not in phrases or data.get("source") != "synthetic_goal_fixture"):
        checks.add("inputs", "乘员输入", "failed", "输入原话、授权动作或来源与所选剧本选项不符。", event)


def _delivery(trace, event):
    """Return an inconsistency only when the raw sink record is missing or contradicts the host."""
    d = event.data
    raw = trace.earlier(event, d.get("adapter_order"))
    fields = ["scope", "step_id", "playback_id", "cursor", "observation", "remaining_samples"]
    if event.kind == "speech.segment":
        fields += ["segment_id", "start_sample", "end_sample"]
    if (not raw or raw.kind != RAW_KINDS[event.kind] or any(k not in d or k not in raw.data for k in fields)
            or d.get("observation") != "sink_acknowledged_pcm" or not isinstance(d.get("cursor"), dict)):
        return "insufficient", "无法将播报定位到原始适配器确认。", [raw, event]
    if (any(d[k] != raw.data[k] for k in fields) or d.get("cause_order") != raw.order
            or (event.kind == "speech.segment" and d.get("item_id") != raw.data.get("candidate_id"))):
        return "failed", "播报记录与接收端确认的片段或游标不符。", [raw, event]
    return None


def _window(trace, user, scope, activity):
    source = trace.earlier(user, user.data.get("trigger_order"))
    if not source:
        return "insufficient", "输入缺少可定位的触发窗口。", [user]
    if scope and source.data.get("scope") != scope:
        return "failed", "实际触发来自另一个任务范围。", [source, user]
    middle = [e for e in trace.events if source.order < e.order < user.order]
    if activity in ("task_active", "task.pending"):
        if source.kind != "task.pending":
            return "failed", "乘员输入没有发生在任务等待窗口。", [source, user]
        if trace.marker_fixture:
            pending = user.data.get("pending")
            if not isinstance(pending, list):
                return "insufficient", "输入时没有采集在途任务快照。", [source, user]
            keys = ("task_id", "scope", "revision", "request_id", "operation")
            if not any(all(item.get(k) == source.data.get(k) for k in keys) for item in pending):
                return "failed", "输入时的在途任务与所指窗口不一致。", [source, user]
        closed = next((e for e in middle if e.data.get("task_id") == source.data.get("task_id") and
                       (e.kind == "task.pending" or (e.kind in ("task.completed", "task.cancelled") and
                        e.data.get("request_id") == source.data.get("request_id")))), None)
    elif activity in ("playback_active", "speech.segment"):
        if source.kind not in ("speech.started", "speech.segment"):
            return "failed", "乘员输入没有发生在已开始的播报窗口。", [source, user]
        if trace.with_adapter and (problem := _delivery(trace, source)):
            return problem[0], problem[1], [e for e in problem[2] if e] + [user]
        if (source.data.get("observation") != "sink_acknowledged_pcm" or
                type(source.data.get("remaining_samples")) is not int):
            return "insufficient", "当前窗口缺少接收端回执或剩余样本。", [source, user]
        if source.data["remaining_samples"] <= 0:
            return "failed", "这段播报在输入前已经没有剩余样本。", [source, user]
        if not source.data.get("playback_id"):
            return "insufficient", "缺少实际播报的标识。", [source, user]
        if trace.marker_fixture:
            playing = user.data.get("playback")
            if not isinstance(playing, dict) or not isinstance(playing.get("cursor"), dict):
                return "insufficient", "未采集插话时的实播游标。", [source, user]
            raw = next((e for e in reversed(trace.events) if e.order < user.order and
                        e.kind in PLAYBACK_PROGRESS
                        and e.data.get("playback_id") == source.data["playback_id"]), None)
            keys = ("playback_id", "step_id", "scope", "cursor", "last_heard_candidate")
            if not raw or any(playing.get(k) != raw.data.get(k) for k in keys):
                return "failed", "乘员插话记录与此前最后的播放端确认不一致。", [source, user]
        closed = next((e for e in middle if e.data.get("playback_id") == source.data.get("playback_id")
                       and e.kind in ("speech.interrupted", "speech.finished")), None)
    else:
        if source.kind not in ("task.completed", "task.status", "speech.segment", "speech.finished", "reference.resolved"):
            return "insufficient", "没有定位到先前实际交付的反馈。", [source, user]
        closed = None
    if closed:
        return "failed", "输入抵达前该窗口已经结束或换代。", [source, closed, user]
    return "passed", "当前输入与更早且仍有效的宿主窗口已关联。", [source, user]


def _required_inputs(trace, plans, checks, style=""):
    coverage = []
    if not plans:
        checks.add("inputs", "乘员输入", "insufficient", "报告缺少本次用例的输入步骤快照。")
    for key, step in plans.items():
        event = trace.inputs.get(key)
        when = step.get("when") or {}
        active = when.get("kind") in ("task_active", "task.pending", "playback_active", "speech.segment")
        if active:
            result, why, refs = (_window(trace, event, when.get("thread", when.get("scope")), when["kind"])
                                 if event else ("insufficient", f"未触发步骤 {key} 的交互窗口。", []))
            coverage.append({"step_id": key, "activity": when["kind"], "optional": bool(step.get("optional")),
                             "status": "triggered" if result == "passed" else "not_triggered",
                             "orders": [e.order for e in refs]})
            if event or not step.get("optional"):
                checks.add("window." + key, "实际触发窗口", result, why, *refs)
        if event is None:
            if not step.get("optional"):
                checks.add("inputs", "乘员输入", "insufficient", f"没有采集步骤 {key} 的实际乘员输入。")
            continue
        if trace.marker_fixture:
            _fixture_input(step, event, style, checks)
        for earlier in step.get("after", []):
            before = trace.inputs.get(earlier)
            if before and before.order >= event.order:
                checks.add("inputs", "乘员输入", "failed", f"步骤 {key} 早于其必要前置输入。", event, before)
        who = step.get("addressee")
        if who and not event.data.get("addressee"):
            checks.add("inputs", "乘员输入", "insufficient", f"输入 {key} 缺少指向对象。", event)
        elif who and who != event.data.get("addressee"):
            checks.add("inputs", "乘员输入", "failed", f"输入 {key} 的指向对象与剧本刺激不符。", event)
    if trace.inputs:
        checks.add("inputs", "乘员输入", "passed", f"已核对 {len(trace.inputs)} 次实际乘员输入。")
    return coverage

def _playback(trace, checks):
    from .interaction.speech import marker_pcm

    sessions = {}
    stops, resumes = {}, {}
    digests = defaultdict(sha256)
    for e in trace.events:
        d = e.data
        if e.kind not in RAW_KINDS:
            continue
        if trace.with_adapter and (problem := _delivery(trace, e)):
            status, why, refs = problem
            checks.add("delivery", "播放接收端原始回执", status, why, *refs)
        pid = d.get("playback_id")
        if not isinstance(pid, str) or not pid:
            checks.add("playback", "播报交付顺序", "insufficient", "播报事件缺少播放标识。", e)
            continue
        if e.kind == "speech.started":
            if pid in sessions:
                checks.add("playback", "播报交付顺序", "failed", "同一播放标识重新从头开始。", e)
            sessions[pid] = {"start": e, "state": "playing", "segments": [], "pause": None, "samples": 0}
            continue
        session = sessions.get(pid)
        if not session:
            checks.add("playback", "播报交付顺序", "insufficient", "缺少这段播报的开始记录。", e)
            continue
        cursor = d.get("cursor")
        if d.get("observation") != "sink_acknowledged_pcm" or not isinstance(cursor, dict):
            checks.add("sink", "播放端消费证据", "insufficient", "缺少模拟播放接收端的确认及样本游标。", e)
            cursor = {}
        if e.kind == "speech.segment":
            if trace.marker_fixture and d.get("consumed_sha256") and isinstance(d.get("text"), str):
                digests[pid].update(marker_pcm(d["text"]))
                if digests[pid].hexdigest() != d["consumed_sha256"]:
                    checks.add("sink", "播放端消费证据", "failed", "合成分段的累计标记音摘要与接收端记录不同。", e)
            n = d.get("ordinal")
            start, end = d.get("start_sample"), d.get("end_sample")
            samples = cursor.get("consumed_samples")
            if not all(type(x) is int for x in (start, end, samples)) or not d.get("consumed_sha256"):
                checks.add("sink", "播放端消费证据", "insufficient", "已播条目缺少样本范围、累计游标或消费摘要。", e)
            elif end <= start or samples <= session["samples"] or cursor.get("segment_index") != n:
                checks.add("sink", "播放端消费证据", "failed", "条目序号与实际确认消费的样本游标不一致。", e)
            else:
                session["samples"] = samples
            if session["state"] != "playing":
                checks.add("playback", "播报交付顺序", "failed", "中断或结束后仍交付了播报条目。", session["pause"], e)
            elif type(n) is not int:
                checks.add("playback", "播报交付顺序", "insufficient", "已交付分段缺少位置。", e)
            elif n != len(session["segments"]) + 1:
                checks.add("playback", "播报交付顺序", "failed", "实际交付的分段有跳过或重复。", e)
            session["segments"].append(e)
        elif e.kind == "speech.interrupted":
            samples = cursor.get("consumed_samples")
            if type(samples) is int and (samples < session["samples"] or d.get("remaining_samples") == 0):
                checks.add("sink", "播放端消费证据", "failed", "停止游标早于已确认位置，或播报已经结束。", e)
            user = trace.origin.get(e.order)
            if session["state"] != "playing":
                checks.add("interrupt", "模拟打断窗口", "failed", "打断时该段播报已经停止。", session["start"], e)
            elif not user or not (session["start"].order < user.order < e.order):
                checks.add("interrupt", "模拟打断窗口", "failed", "没有独立的后到乘员输入发生在播报开始与停止之间。", session["start"], user, e)
            elif d.get("cursor") is None:
                checks.add("interrupt", "模拟打断窗口", "insufficient", "停止回执缺少播放游标。", user, e)
            else:
                checks.add("interrupt", "模拟打断窗口", "passed", "乘员输入发生在正在播放的窗口，并收到带游标的停止回执。", session["start"], user, e)
            session.update(state="paused", pause=e)
            if user:
                stops[user.order] = e
        elif e.kind == "speech.resumed":
            stop = session["pause"]
            if session["state"] != "paused" or stop is None:
                checks.add("resume", "恢复播报位置", "failed", "没有同一次播报的先前停止回执。", e)
            elif d.get("cursor") is None or stop.data.get("cursor") is None:
                checks.add("resume", "恢复播报位置", "insufficient", "停止或恢复缺少可核对的游标。", stop, e)
            elif d["cursor"] != stop.data["cursor"]:
                checks.add("resume", "恢复播报位置", "failed", "恢复的位置与停止游标不同。", stop, e)
            else:
                checks.add("resume", "恢复播报位置", "passed", "同一播报从已确认的停止游标继续。", stop, e)
            session["state"] = "playing"
            user = trace.origin.get(e.order)
            if user:
                resumes[user.order] = e
        else:
            session["state"] = "finished"
    return sessions, stops, resumes


def _generations(trace, checks):
    requests, latest, ended = {}, {}, set()
    arrivals, dispositions, accepted, completed, visible = {}, set(), {}, set(), {}
    stale = []
    for e in trace.events:
        d = e.data
        if e.kind not in {"task.pending", "task.result_ready", "task.result_received", "task.accepted", "candidates.published",
                          "task.completed", "task.cancelled", "task.stale", "tool.commit"}:
            continue
        task, revision, request = d.get("task_id"), d.get("revision"), d.get("request_id")
        if not isinstance(task, str) or type(revision) is not int or not isinstance(request, str) or not d.get("scope"):
            checks.add("tasks", "任务代际和范围", "insufficient", "任务事件缺少 ID、范围、代际或请求标识。", e)
            continue
        if e.kind == "task.pending":
            if request in requests or (task in latest and revision <= latest[task].data["revision"]):
                checks.add("tasks", "任务代际和范围", "failed", "请求标识被重复使用或任务代际没有前进。", latest.get(task), e)
            requests[request] = e
            latest[task] = e
            continue
        start = requests.get(request)
        if not start:
            checks.add("tasks", "任务代际和范围", "insufficient", "结果或状态变化找不到原始待处理请求。", e)
            continue
        if (task, revision, d.get("scope")) != (start.data["task_id"], start.data["revision"], start.data["scope"]):
            checks.add("tasks", "任务代际和范围", "failed", "同一请求的任务、代际或范围被替换。", start, e)
            continue
        if e.kind == "task.result_ready":
            continue  # A read-only service may finish computing before this generation becomes obsolete.
        if e.kind == "task.result_received":
            arrivals[e.order] = e
            continue  # Receiving a late or duplicate result has no side effect.
        arrival = arrivals.get(d.get("cause_order"))
        same_arrival = arrival is not None and arrival.data.get("request_id") == request
        if e.kind in ("task.stale", "task.accepted") and same_arrival:
            if arrival.order in dispositions:
                checks.add("tasks", "任务代际和范围", "failed", "一次到达产生了多次接受或拒绝处置。", arrival, e)
            dispositions.add(arrival.order)
        superseded = latest.get(task) != start or request in ended or request in completed
        if e.kind == "task.stale":
            stale.append(e)
            if not same_arrival:
                checks.add("versions", "失效结果处置", "insufficient", "失效处置缺少对应的结果到达事件。", start, e)
            if d.get("visible_candidate_ids") is not None and d["visible_candidate_ids"] != visible.get(d["scope"], []):
                checks.add("versions", "失效结果处置", "failed", "旧结果到达后覆盖了当前可见候选列表。", start, e)
            if d.get("accepted") is not False or d.get("current_revision") != latest[task].data["revision"]:
                checks.add("versions", "失效结果处置", "failed", "旧结果被接受，或被标为错误的当前代际。", start, latest[task], e)
            if not superseded:
                checks.add("versions", "失效结果处置", "failed", "仍然有效的任务被当作旧结果丢弃。", start, e)
            elif not d.get("reason"):
                checks.add("versions", "失效结果处置", "insufficient", "失效处置缺少原因。", start, e)
            else:
                checks.add("versions", "失效结果处置", "passed", "旧代际或已取消请求的晚到结果被丢弃。", start, latest[task], e)
            ended.add(request)
        elif superseded:
            checks.add("versions", "失效结果处置", "failed", "已被替换或取消的请求仍产生完成、取消或提交。", start, latest.get(task), e)
        elif e.kind == "task.cancelled":
            ended.add(request)
        elif e.kind == "task.accepted":
            if not same_arrival:
                checks.add("tasks", "任务代际和范围", "insufficient", "结果接受记录缺少相应到达事件。", start, e)
            if d.get("accepted") is not True or request in accepted:
                checks.add("tasks", "任务代际和范围", "failed", "结果接受状态不明确或同一请求被重复接受。", start, e)
            accepted[request] = arrival
        elif request not in accepted:
            checks.add("tasks", "任务代际和范围", "insufficient", "完成或提交缺少当代请求的接受回执。", start, e)
        elif e.kind == "candidates.published":
            items = d.get("items")
            if not isinstance(items, list) or not isinstance(d.get("candidate_ids"), list):
                checks.add("versions", "失效结果处置", "insufficient", "缺少已发布候选及其 ID。", e)
            elif [i.get("id") for i in items] != d["candidate_ids"]:
                checks.add("versions", "失效结果处置", "failed", "已发布候选 ID 与呈现数据不一致。", e)
            else:
                source = accepted[request]
                result = source.data.get("result") if source else None
                if not isinstance(result, dict) or not isinstance(result.get("matches"), list):
                    checks.add("versions", "失效结果处置", "insufficient", "已发布候选缺少该代际接收的原始结果。", source, e)
                elif items != result["matches"]:
                    checks.add("versions", "失效结果处置", "failed", "已发布候选与本代际实际接收的服务结果不同。", source, e)
                visible[d["scope"]] = d["candidate_ids"]
        elif e.kind == "task.completed":
            if request in completed:
                checks.add("tasks", "任务代际和范围", "failed", "同一请求被重复完成。", start, e)
            completed.add(request)
    for order in arrivals.keys() - dispositions:
        checks.add("tasks", "任务代际和范围", "insufficient", "已到达的结果缺少接受或拒绝处置。", arrivals[order])
    for end in trace.by_kind["interaction.finished"]:
        if "visible_candidates" in end.data and end.data["visible_candidates"] != visible:
            checks.add("versions", "失效结果处置", "failed", "最终候选与最后一次有效发布不一致。", end)
    return requests, stale


WRITE_OPERATIONS = {
    "route.navigate": {"trip.start", "trip.replace_destination"}, "route.restore": {"trip.start", "trip.replace_destination"},
    "route.parking": {"trip.replace_destination"}, "route.stops": {"trip.add_stop"}, "task.cancel": {"trip.cancel"},
    "seat.massage": {"seat.set_massage"}, "seat.heat": {"seat.set_heat"}, "hvac.temperature": {"hvac.set_temperature"},
    "media.artist": {"media.play"}, "media.song": {"media.play"}, "media.volume": {"media.set"},
    "media.next": {"media.next"}, "map.view": {"map.set_view", "map.zoom"}, "cabin.lights": {"light.set"},
}


def _ledger(trace, report, plans, checks):
    rows = report.get("commits")
    if not isinstance(rows, list):
        checks.add("ledger", "实际提交与授权", "insufficient", "没有采集提交账本。")
        return {}
    engine_events = report.get("engine_events")
    if not isinstance(engine_events, list) or not engine_events:
        checks.add("ledger", "实际提交与授权", "insufficient", "原始引擎账本未采集。")
        engine_events = []
    engine_commits = {r["seq"]: r["data"] for r in engine_events if r.get("kind") == "tool.commit"}
    arguments = {r["data"]["id"]: r["data"].get("args") for r in engine_events if r.get("kind") == "tool.request"}
    entries = {r["seq"]: r for r in rows if isinstance(r, dict) and type(r.get("seq")) is int}
    linked = {}
    authorized_writes = set()
    for e in trace.by_kind["tool.commit"]:
        row = entries.get(e.engine_seq)
        if not row or not isinstance(row.get("changes"), dict) or not isinstance(row.get("before"), dict):
            checks.add("ledger", "实际提交与授权", "insufficient", "工具提交缺少可核对的账本序号或状态前后值。", e)
            continue
        raw = engine_commits.get(e.engine_seq)
        if raw is None:
            checks.add("ledger", "实际提交与授权", "insufficient", "提交无法定位到原始引擎账本。", e)
        elif any(raw.get(k) != row.get(k) or e.data.get(k) != raw.get(k) for k in ("id", "name", "changes")):
            checks.add("ledger", "实际提交与授权", "failed", "时间线、原始引擎账本与状态提交记录互相矛盾。", e)
        if e.engine_seq in linked:
            checks.add("ledger", "实际提交与授权", "failed", "同一笔账本写入被计作多次提交。", linked[e.engine_seq], e)
        linked[e.engine_seq] = e
        user = trace.origin.get(e.order)
        if not user:
            checks.add("ledger", "实际提交与授权", "insufficient", "无法将写入追溯到授权的乘员输入。", e)
        elif user.data.get("addressee") != "assistant":
            checks.add("noncommand", "旁白与附和零写入", "failed", "非助手命令导致了车机写入。", user, e)
        else:
            actions = _actions(plans.get(user.data.get("step_id")), user)
            name = row.get("name")
            allowed = [a for a in actions if a.get("thread") == e.data.get("scope")
                       and name in WRITE_OPERATIONS.get(a.get("act"), set())]
            if actions and not allowed:
                checks.add("ledger", "实际提交与授权", "failed", f"输入没有授权该范围的 {name} 写入。", user, e)
            elif not actions:
                checks.add("ledger", "实际提交与授权", "insufficient", "无法确定实际选择的输入对该操作的授权。", user, e)
            else:
                args = arguments.get(row.get("id")) or {}
                identity = (user.order, name, str(sorted(args.items())))
                if identity in authorized_writes:
                    checks.add("ledger", "实际提交与授权", "failed", "一次授权产生多笔相同车机操作。", user, e)
                authorized_writes.add(identity)
    if set(entries) != set(linked) or set(engine_commits) != set(entries) or len(entries) != len(rows):
        checks.add("ledger", "实际提交与授权", "insufficient", "时间线与提交账本不能逐笔对应。")
    for event in trace.events:
        if event.kind not in ("task.pending", "task.cancelled", "speech.interrupted", "tool.commit"):
            continue
        user = trace.origin.get(event.order)
        if event.kind == "task.cancelled":
            actions = _actions(plans.get(user.data.get("step_id")), user) if user else []
            if not user:
                checks.add("scope", "取消作用范围", "insufficient", "取消缺少发起方。", event)
            elif not any(a.get("act") == "task.cancel" and a.get("thread") == event.data.get("scope") for a in actions):
                checks.add("scope", "取消作用范围", "failed", "取消命中了未获授权的源任务或其他分支。", user, event)
        if user and user.data.get("addressee") in ("backchannel", "passenger"):
            checks.add("noncommand", "旁白与附和零写入", "failed", "附和或向副驾说话导致了任务启动、取消、打断或状态提交。", user, event)
    if engine_events:
        from .engine import Engine
        try:
            state = Engine.replay(engine_events).inspect()["state"]
        except (KeyError, TypeError, ValueError):
            checks.add("state_replay", "模拟引擎重验", "insufficient", "当前引擎无法从这份归档重建可核对的终态。")
        else:
            if report.get("final_state") is None:
                checks.add("state_replay", "模拟引擎重验", "insufficient", "没有采集运行终态。")
            elif state != report["final_state"]:
                checks.add("state_replay", "模拟引擎重验", "failed", "保存的终态与原始引擎逐条重放的状态不同。")
            else:
                checks.add("state_replay", "模拟引擎重验", "passed", f"已由原始引擎重建终态，并核对 {len(entries)} 笔提交。")
    return entries
