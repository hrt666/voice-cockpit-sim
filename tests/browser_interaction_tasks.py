"""Exercise the task workbench from the cockpit home, including the persistent experiment handoff."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check(browser, url, folder, require_execution):
    page = browser.new_page(locale="zh-CN", viewport={"width": 1280, "height": 850})
    failures = []
    page.on("pageerror", lambda err: failures.append(str(err)))
    page.goto(url + "/")
    page.get_by_role("link", name="任务剧本工作台").click()
    ui = page.locator
    expect(ui("#workspace")).to_be_enabled()
    for n in range(1, 9):
        key = f"task-{n:02}"
        ui("#library").select_option("example/" + key)
        expect(ui("#case-id")).to_contain_text(key.upper())
        ui("#validate").click()
        expect(ui("#status")).to_contain_text("校验通过")
        with page.expect_download() as download:
            ui("#export").click()
        path = folder / (key + ".json")
        download.value.save_as(path)
        assert json.loads(path.read_text()) == json.loads((ROOT / "examples/tasks" / path.name).read_text())

    ui("#library").select_option("example/task-04")
    ui("#title").fill("宁波餐厅 · 筛选复跑")
    ui("#goal").fill("先导航去宁波野生动物园。")
    expect(ui('[data-intent="zoo"] [data-role="text"]')).to_have_value("先导航去宁波野生动物园。")
    ui('#case-brief [data-role="priority"]').select_option("中")
    budget = ui('[data-intent="budget"]')
    budget.locator(":scope > summary").click()
    budget.locator("details > summary").click()
    budget.locator('[data-role="price_gt"]').fill("400")
    ui("#validate").click()
    expect(ui("#status")).to_contain_text("价格下界须小于上界")
    budget.locator('[data-role="price_gt"]').fill("210")
    ui("#acceptance-label").click()
    criterion = ui('[data-check="filters"]')
    criterion.locator(":scope > summary").click()
    criterion.locator('[data-role="price_gt"]').fill("210")
    criterion.locator('[data-role="description"]').fill("本轮可见餐厅人均高于 210 元且不超过 400 元。")
    ui("#save").click()
    expect(ui("#status")).to_contain_text("已保存到本浏览器")
    saved_key = ui("#library").input_value()
    page.reload()
    expect(ui("#workspace")).to_be_enabled()
    ui("#library").select_option(saved_key)
    expect(ui('#case-brief [data-role="priority"]')).to_have_value("中")
    with page.expect_download() as download:
        ui("#export").click()
    saved = folder / "edited-task-04.json"
    download.value.save_as(saved)
    data = json.loads(saved.read_text())
    spec = data["interaction"]
    assert data["passenger"]["goal"] == "先导航去宁波野生动物园。"
    assert spec["example"] == json.loads((folder / "task-04.json").read_text())["interaction"]["example"]
    assert next(i for i in spec["intents"] if i["id"] == "budget")["options"][0]["actions"][0]["args"]["price_gt"] == 210
    assert next(i for i in spec["acceptance"] if i["id"] == "filters")["expect"]["price_gt"] == 210
    ui("#file").set_input_files(saved)
    expect(ui("#library")).to_have_value(re.compile("^import/"))
    imported_key = ui("#library").input_value()
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 850})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
    page.set_viewport_size({"width": 1280, "height": 850})

    runs = []
    for n in range(1, 9):
        key = f"task-{n:02}"
        ui("#library").select_option(imported_key if n == 4 else "example/" + key)
        expected = data if n == 4 else json.loads((folder / (key + ".json")).read_text())
        ui("#run").click()
        expect(ui("#interaction-result")).to_be_visible()
        expect(ui("#interaction-summary")).to_contain_text(key.upper())
        run_id = ui("#interaction-replay").get_attribute("href").split("=")[-1]
        assert re.fullmatch(r"[a-f0-9]{32}", run_id)
        assert ui("#interaction-history").get_attribute("href") == "/experiments#run=" + run_id
        report = page.request.get(url + "/api/experiments/runs/" + run_id).json()
        assert report["run_id"] == run_id and report["config"]["scenario"]["script"] == expected
        journal = [r for r in report["timeline"] if r["kind"] == "user.utterance"]
        if require_execution:
            assert report["execution"]["status"] == "completed" and journal, (key, report["errors"])
        elif not journal:
            assert report["task"]["status"] != "passed"
        runs.append((key, run_id, report["execution"]["status"], report["task"]["status"], len(journal)))
    ui("#interaction-history").click()
    expect(ui("#run-id")).to_have_value(runs[-1][1])
    ui("#open-replay").click()
    expect(ui("#run-a")).to_have_value(runs[-1][1])
    assert not failures, failures
    assert len({row[1] for row in runs}) == 8
    print("Chromium", browser.version, "· 8 份模板校验导出、改价、拒绝无效区间、保存刷新、导入并试跑。")
    for row in runs:
        print(*row)
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    parser.add_argument("--require-execution", action="store_true", help="在集成分支同时要求八次运行实际出现乘员输入")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        proc = subprocess.Popen([sys.executable, "-B", "-m", "cabin", "serve", "--port", "0",
                                 "--runs-dir", str(folder / "runs")], cwd=ROOT, stdout=subprocess.PIPE, text=True)
        try:
            url = re.search(r"http://127\.0\.0\.1:\d+", proc.stdout.readline()).group()
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=args.chromium,
                                             args=["--disable-gpu", "--disable-background-networking"])
                check(browser, url, folder, args.require_execution)
                browser.close()
        finally:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    main()
