"""Run saved interaction cases through the same local UI and downloads as a reviewer."""

import argparse
import json
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from browser_experiments import download, run, serve


def check_variant(page, folder, origin):
    page.goto(origin)
    page.get_by_role("link", name="实验运行台").click()
    expect(page.locator("#setup")).to_be_enabled()
    page.locator("#scene").select_option("task/task-04-withdraw")
    page.locator("#style").fill("礼貌")
    page.locator("#add-arm").click()
    rows = run(page, 2)
    assert [row["task"] for row in rows] == ["passed", "unfulfilled"]
    expect(page.locator("#candidate-list li")).to_have_count(3)
    expect(page.locator("#candidate-list")).to_contain_text("nb_home")
    good = download(page, folder)
    assert good["final_state"]["trip"]["destination"] == "nb_tide_house"
    assert good["config"]["user"]["spec"]["style"] == "礼貌"
    page.locator("#batch-rows button").nth(1).click()
    expect(page.locator("#identity")).to_contain_text(rows[1]["run_id"])
    bad = download(page, folder)
    assert any(c["id"] == "withdraw-bound" and c["status"] == "failed" for c in bad["task"]["score"]["checks"])
    page.locator("#open-replay").click()
    expect(page.locator("#replay-content")).to_be_visible()
    expect(page.locator("#outcomes [data-check-id=withdraw-bound]").first).to_contain_text("失败")
    print("TASK-04 withdrawal, two reports downloaded, failure located in replay")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chromium)
        page = browser.new_page(locale="zh-CN", viewport={"width": 1440, "height": 960})
        errors, external = [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        def local(route):
            if route.request.url.startswith(origin + "/"):
                route.continue_()
            else:
                external.append(route.request.url)
                route.abort()
        page.route("**/*", local)
        folder = Path(tmp)
        with serve(folder) as origin:
            check_variant(page, folder, origin)
        browser.close()
        assert not errors and not external, (errors, external)


if __name__ == "__main__":
    main()
