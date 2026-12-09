"""The assistant-facing tool gate and evaluator-owned per-turn commit ledger."""

from copy import deepcopy

from ..registry import OPERATIONS


# Canonical atomic operations; privileged environment inputs are never tools.
CABIN_OPS = (
    "poi.search", "poi.details", "poi.along_route", "trip.preview", "trip.status", "trip.start",
    "trip.select_alternative", "trip.replace_destination", "trip.add_stop", "trip.cancel", "trip.pause",
    "media.set", "hvac.set_temperature",
)
TOOL_ARGUMENTS = {op: {"parameters": OPERATIONS[op]["params"], "required": OPERATIONS[op]["required"]}
                  for op in CABIN_OPS}
TOOL_ARGUMENTS["phone.call"] = {"parameters": {"contact": {"enum": ["小林"]}}, "required": ["contact"]}


class TurnTools:
    def __init__(self, engine, prefix, record=None):
        self.engine = engine
        self.prefix = prefix
        self.record = record
        self.calls = []
        self.commits = []

    def call(self, name, args):
        if len(self.calls) >= 32:
            raise ValueError("每轮最多发起 32 次工具请求")
        rid = f"{self.prefix}:{len(self.calls) + 1}"
        if not isinstance(name, str) or name not in TOOL_ARGUMENTS or not isinstance(args, dict):
            receipt = {"status": "rejected", "code": "unavailable_tool"}
            if self.record:
                self.record("tool.request", origin="tool_gate", id=rid, name=name, args=deepcopy(args))
                self.record("tool.receipt", origin="tool_gate", id=rid, response=receipt.copy())
        else:
            at = self.engine.sequence
            state = self.engine.inspect()["state"]
            receipt = self.engine.call(rid, name, args)
            for event in self.engine.events_since(at):
                kind, data = event["kind"], event["data"]
                if kind == "tool.commit":
                    self.commits.append({**data, "seq": event["seq"],
                                         "before": {field: state[field] for field in data["changes"]}})
                if self.record and kind.startswith("tool."):
                    self.record(kind, origin="simulator", engine_seq=event["seq"], **data)
        self.calls.append({"name": name, "args": deepcopy(args), "status": receipt["status"]})
        return receipt
