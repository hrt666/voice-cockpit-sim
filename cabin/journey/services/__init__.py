"""Versioned offline services exposed by the journey tool gate."""

from . import city, content, controls, dining, energy
from ..places import PLACES
from .schema import validate


PACK = "offline-v1"
MODULES = (city, content, controls, dining, energy)
OPS = {name: spec for module in MODULES for name, spec in module.OPS.items()}
HANDLERS = {name: module.resolve for module in MODULES for name in module.OPS}


def initial():
    return {**controls.initial(), "journey_progress": {"position_m": 0, "battery_pct": 49, "visited": []}}


def validate_progress(action):
    battery, position, visited = (action[key] for key in ("battery_pct", "position_m", "visited"))
    if type(battery) is not int or not 0 <= battery <= 100 or type(position) is not int:
        raise ValueError("模拟电量须为 0–100 的整数，位置须为整米。")
    if (not isinstance(visited, list) or len(visited) > len(PLACES)
            or any(not isinstance(p, str) or p not in PLACES for p in visited)
            or len(visited) != len(set(visited))):
        raise ValueError("已到访站点须为互不重复的夹具地点编号。")


def resolve(name, args, state, seat):
    validate(OPS[name], args)
    return HANDLERS[name](name, args, state, seat)
