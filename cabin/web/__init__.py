"""Static assets shared by the local cockpit, task, experiment and replay pages."""

from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent / "static"


def asset(name):
    """Share one accessible workbench navigation across the four local HTML entry points."""
    path = STATIC_DIR / name
    if path.suffix != ".html":
        return path.read_bytes()
    current = "/" if name == "panel.html" else "/" + path.stem
    navigation = (STATIC_DIR / "navigation.html").read_text(encoding="utf-8")
    navigation = navigation.replace("{{tasks_label}}", "任务剧本工作台" if current == "/" else "任务剧本")
    link = f'href="{current}"'
    navigation = navigation.replace(link, link + ' aria-current="page"')
    return path.read_text(encoding="utf-8").replace("{{navigation}}", navigation).encode()
