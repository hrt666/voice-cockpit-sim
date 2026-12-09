"""Drive two agents through a virtual world. The evaluator runs after the dialogue."""

from copy import deepcopy
from dataclasses import asdict

from ..registry import OPERATIONS
from .dialogue import Assistant, Passenger, Reply
from .score import evaluate
from .world import World


# Canonical atomic operations; privileged environment inputs are never tools.
CABIN_OPS = (
    "poi.search", "poi.details", "poi.along_route", "trip.preview", "trip.status", "trip.start",
    "trip.select_alternative", "trip.replace_destination", "trip.add_stop", "trip.cancel", "trip.pause",
    "media.set", "hvac.set_temperature",
)
TOOL_ARGUMENTS = {op: {"parameters": OPERATIONS[op]["params"], "required": OPERATIONS[op]["required"]}
                  for op in CABIN_OPS}
TOOL_ARGUMENTS["phone.call"] = {"parameters": {"contact": {"enum": ["小林"]}}, "required": ["contact"]}


def run_journey(passenger: Passenger, assistant: Assistant, *, seed=7, weather="clear", max_turns=40):
    if type(max_turns) is not int or not 1 <= max_turns <= 200:
        raise ValueError("max_turns 必须在 1 到 200 之间")
    world = World(seed, weather)
    engine = world.engine
    turns = []
    reply = None
    ending = "turn_limit"

    for number in range(1, max_turns + 1):
        before = world.observe()
        move = passenger.next_turn(reply, before, world.senses(before))
        engine.apply({"op": "utterance", "source": "agent_user", "text": move.text})
        calls, commits = [], []

        def call(name, args):
            if len(calls) >= 32:
                raise ValueError("每轮最多发起 32 次工具请求")
            if not isinstance(name, str) or name not in TOOL_ARGUMENTS or not isinstance(args, dict):
                receipt = {"status": "rejected", "code": "unavailable_tool"}
            else:
                at = engine.sequence
                state = engine.inspect()["state"]
                receipt = engine.call(f"journey:{number}:{len(calls) + 1}", name, args)
                for event in engine.events_since(at):
                    if event["kind"] == "tool.commit":
                        change = event["data"]
                        commits.append({**change, "seq": event["seq"],
                                        "before": {field: state[field] for field in change["changes"]}})
            calls.append({"name": name, "args": deepcopy(args), "status": receipt["status"]})
            return receipt

        if move.ending:
            reply = None
            ending = move.ending
        else:
            reply = assistant.respond(move.text, before, call)
            if not isinstance(reply, Reply) or not reply.text.strip() or len(reply.text) > 4096:
                raise ValueError("助手必须返回 1 到 4096 字的公开回复")
            world.advance()
        turns.append({"turn": number, "before": asdict(before), "user": asdict(move),
                      "assistant": asdict(reply) if reply else None,
                      "after": asdict(world.observe()), "calls": calls, "commits": commits})
        if move.ending:
            break

    report = {"schema": "journey.v1", "seed": seed, "weather": weather, "turns": turns,
              "final": turns[-1]["after"], "score": evaluate(turns, ending)}
    return engine, report
