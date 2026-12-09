"""Opt-in, fictional driving corridor. Coordinates are metres from the same origin."""

from ..domain import DomainError

PLACES = {
    "reed_lake": ("芦光湖", "苇岸路1号", "游玩", 75600, 0, None),
    "lantern_house": ("纸灯工坊", "灯溪路9号", "游玩", 79800, 0, None),
    "cloud_terrace": ("云墨台", "云梯路3号", "游玩", 98000, 0, None),
    "brook_rest": ("溪口休息区", "合成走廊35公里", "卫生间", 35000, 0, None),
    "pine_charge": ("松桥补能站", "合成走廊52公里", "充电站", 52500, 0, None),
}

GUIDE = {
    "reed_lake": {"setting": "户外", "lodging": True, "detail": "栈桥旁有观鸟屋，傍晚开放。"},
    "lantern_house": {"setting": "室内", "lodging": False, "detail": "展厅可以体验扎灯，下午有演示。"},
    "cloud_terrace": {"setting": "户外", "lodging": False, "detail": "步道尽头是观景台，雨天台阶较滑。"},
}


def place_simulated_call(args, state):
    if args != {"contact": "小林"}:
        raise DomainError("unknown_demo_contact", "模拟通讯录仅有虚构联系人小林。")
    phone = {"last_contact": "小林", "calls": state["phone"]["calls"] + 1}
    return {"phone": phone}, {"contact": "小林", "outcome": "模拟通话已结束"}
