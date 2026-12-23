"""Named stress cases derived from the versioned examples, never from a user's edits."""

from .schema import EXAMPLES, read_script, validate


def withdraw_budget():
    """Drop only the lower price bound while the stricter search is still pending."""
    script = read_script(EXAMPLES / "task-04.json")
    script.update(id="task-04-withdraw", title="条件变更 · 撤销价格下限")
    spec = script["interaction"]
    spec["objective"] = "撤销价格下限，保留沿途、本地特色、评分和价格上限"
    spec["example"] = spec["example"].replace(" → 追问", " → 不限最低价，其他要求都保留 → 追问")
    goals = spec["intents"]
    price = next(g for g in goals if g["id"] == "price")
    goals.insert(goals.index(price), {
        "id": "withdraw", "after": ["budget"], "optional": False, "addressee": "assistant",
        "when": {"kind": "task_active", "thread": "food"},
        "options": [{"text": "不限最低价了，人均还是不能超过 400，其他要求都保留。",
                     "actions": [{"act": "place.refine", "thread": "food", "args": {"withdraw": "price_gt"}}]}],
    })
    price["after"] = ["withdraw"]
    for option in price["options"]:
        option["actions"][0]["args"]["ref"]["from"] = "withdraw"
    rules = {r["id"]: r for r in spec["acceptance"] + spec["forbidden"]}
    rules["rating-reference"]["expect"]["ref"]["from"] = "withdraw"
    for name in ("filters", "late-filter", "old-results"):
        rules[name]["at"] = "withdraw"
    del rules["filters"]["expect"]["price_gt"]
    rules["filters"]["description"] = "最终候选满足沿途、评分、本地特色和每人 400 元上限。"
    spec["acceptance"].append({
        "id": "withdraw-bound", "at": "withdraw", "kind": "result",
        "expect": {"thread": "food", "withdraw": "price_gt"},
        "description": "只撤销价格下限，新查询实际找回旧下限排除的候选。",
    })
    return validate(script)
