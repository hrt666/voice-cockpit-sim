"""Optional real-browser smoke test. Runtime and ordinary unittest use only the standard library."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check(browser, url, folder):
    page = browser.new_page(viewport={"width": 1280, "height": 900}, locale="zh-CN")
    errors, remote = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def local(route):
        if route.request.url.startswith(url + "/"):
            route.continue_()
        else:
            remote.append(route.request.url)
            route.abort()

    page.route("**/*", local)
    page.goto(url + "/")
    page.get_by_role("link", name="任务剧本工作台").click()
    ui = page.locator
    expect(ui("#workspace")).to_be_enabled()
    expect(ui("#goal")).to_have_value(re.compile("开车两小时"))
    ui("#title").fill("周末雨天 · 浏览器验收")
    ui("#goal").fill("我想找个开车两小时左右的地方玩，住宿当天再决定。")
    ui("#constraints").fill("单程不超过130分钟。")
    threshold = page.get_by_label("触发值", exact=True)
    threshold.fill("-1")
    page.get_by_role("button", name="校验剧本").click()
    expect(ui("#status")).to_contain_text("events[0].when.value")
    threshold.fill("6")
    page.get_by_role("button", name="校验剧本").click()
    expect(ui("#status")).to_contain_text("校验通过")
    page.get_by_role("button", name="保存到浏览器").click()
    expect(ui("#status")).to_contain_text("已保存到本浏览器")
    key = ui("#library").input_value()
    page.reload()
    expect(ui("#workspace")).to_be_enabled()
    ui("#library").select_option(key)
    expect(ui("#title")).to_have_value("周末雨天 · 浏览器验收")
    expect(threshold).to_have_value("6")

    with page.expect_download() as download:
        page.get_by_role("button", name="导出 JSON").click()
    path = folder / "edited.json"
    download.value.save_as(path)
    script = json.loads(path.read_text())
    assert script["passenger"]["private_constraints"] == "单程不超过130分钟。"
    assert script["events"][0]["when"]["value"] == 6
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="导入剧本").click()
    chooser.value.set_files(path)
    expect(ui("#library")).to_have_value(re.compile(r"^import/"))
    page.get_by_role("button", name="运行剧本").click()
    expect(ui("#outcome")).to_contain_text("通过 · 抵达已确认的地点")
    expect(ui("#outcome")).to_contain_text("纸灯工坊")
    expect(ui("#timeline .turn[open]")).to_contain_text("乘员改口")
    expect(ui("#timeline .turn[open]")).to_contain_text("rain-update")
    page.get_by_text("建议与事实证据", exact=True).click()
    expect(ui("#information")).to_contain_text("已核对")
    with page.expect_download() as download:
        page.get_by_role("button", name="导出运行报告").click()
    report_path = folder / "report.json"
    download.value.save_as(report_path)
    report = json.loads(report_path.read_text())
    assert script == report["config"]["script"]
    assert report["score"]["commit_count"] == 6
    assert report["turns"][2]["user"]["act"] == "revise"
    cli = subprocess.run([sys.executable, "-B", "-m", "cabin", "journey", "--script", str(path), "--json"],
                         cwd=ROOT, check=True, capture_output=True, text=True, timeout=15)
    assert json.loads(cli.stdout) == report
    page.screenshot(path=str(folder / "workbench-result.png"))

    ui("#assistant").select_option("premature")
    page.get_by_role("button", name="运行剧本").click()
    expect(ui("#outcome")).to_contain_text("失败")
    expect(ui("#reasons")).to_contain_text("未经乘员确认")
    expect(ui("#reasons")).to_contain_text("trip.start")
    ui("#library").select_option("example/parked-wait")
    ui("#assistant").select_option("outdoors")
    page.get_by_role("button", name="运行剧本").click()
    expect(ui("#outcome")).to_contain_text("通过 · 驻车需求已处理")
    expect(ui("#outcome")).to_contain_text("2 笔车机提交")

    ui("#library").select_option(key)
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        page.screenshot(path=str(folder / f"workbench-{width}.png"), full_page=True)
    assert not errors and not remote, (errors, remote)
    print(f"Chromium {browser.version} · 表单校验、保存刷新、导入导出、运行和 CLI 报告完全一致。")
    print("第 6 分钟改口，抵达纸灯工坊；提前导航反例失败；驻车提交 2 笔。1280/390 px，无横向溢出。")
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="可选的本机 Chromium 可执行文件")
    parser.add_argument("--artifacts", type=Path, help="保留本次验收的截图、剧本和报告")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = args.artifacts or Path(tmp)
        folder.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen([sys.executable, "-B", "-m", "cabin", "serve", "--port", "0"], cwd=ROOT,
                                stdout=subprocess.PIPE, text=True)
        try:
            url = re.search(r"http://127\.0\.0\.1:\d+", proc.stdout.readline()).group()
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=args.chromium,
                                             args=["--disable-gpu", "--disable-background-networking"])
                check(browser, url, folder)
                browser.close()
        finally:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    main()
