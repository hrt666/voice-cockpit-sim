"""Local browser acceptance for the workbench, suite pause/resume, gates and diagnosis."""

import argparse
import json
import subprocess
import sys
import tempfile
import zipfile
from hashlib import sha256
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from browser_experiments import ROOT, download, run, serve


def capture(page, folder, name):
    page.evaluate("document.fonts.ready")
    page.evaluate("window.scrollTo(0, 0)")
    page.screenshot(path=str(folder / (name + ".png")), animations="disabled")


def widths(page):
    for width in (320, 390, 768, 885, 1280, 1440):
        page.set_viewport_size({"width": width, "height": 960})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (page.url, width)
        for selector in (".queue-table", ".event-list", "#script-library", ".box"):
            assert page.locator(selector + ":visible").evaluate_all(
                "(nodes) => nodes.every(n => n.scrollWidth <= n.clientWidth + 1)"), (page.url, selector, width)


def keyboard(page, selector):
    node = page.locator(selector)
    node.focus()
    expect(node).to_be_focused()
    node.press("Enter")


def single(page, origin, folder):
    ui = page.locator
    page.goto(origin)
    expect(ui("#signal")).to_have_text("引擎在线")
    expect(ui("#launch-task")).to_be_enabled()
    page.keyboard.press("Tab")
    expect(ui(".skip")).to_be_focused()
    assert ui(".skip").evaluate("el => getComputedStyle(el).outlineStyle") != "none"
    page.keyboard.press("Enter")
    expect(ui("main")).to_be_focused()
    widths(page)
    capture(page, folder, "home")
    ui("#temperature").fill("24")
    keyboard(page, "#manual-climate")
    expect(ui("#driver-temp")).to_have_text("24")
    expect(ui("#events")).to_contain_text("manual.commit")
    capture(page, folder, "manual")
    keyboard(page, "nav a[href='/tasks']")
    expect(ui("#workspace")).to_be_enabled()
    ui("#library-filter").fill("07")
    expect(ui("#preset-choices button:visible")).to_have_count(1)
    keyboard(page, "#preset-choices button:visible")
    expect(ui("#library")).to_have_value("example/task-07")
    ui("#library-filter").clear()
    expect(ui("#preset-choices button:visible")).to_have_count(8)
    expect(ui("#preset-choices button[aria-pressed=true]")).to_have_count(1)
    widths(page)
    capture(page, folder, "config")
    ui("#style").fill("请用礼貌语气。")
    keyboard(page, "#compare-user")
    expect(ui("#setup")).to_be_enabled()
    expect(ui("#style")).to_have_value("请用礼貌语气。")
    ui("#style").fill("自然表达。")
    keyboard(page, "#add-arm")
    ui("[name=preset]").nth(1).select_option("premature")
    capture(page, folder, "experiments")
    rows = run(page, 2)
    assert [r["task"] for r in rows] == ["passed", "unfulfilled"]
    good = download(page, folder)
    assert good["final_state"]["climate"]["driver"] == 23
    assert good["initial_state"]["climate"]["driver"] == 21
    assert good["provenance"]["stages"][0]["source"] == "local_fixture"
    expect(ui("#stage-versions")).to_contain_text("本机夹具")
    widths(page)
    capture(page, folder, "results")
    keyboard(page, "#open-replay")
    expect(ui("#outcomes article")).to_have_count(2)
    expect(ui("#run-b")).to_have_value(rows[1]["run_id"])
    expect(ui("#final-diff")).to_contain_text("climate.driver")
    expect(ui("#final-diff")).to_contain_text("23 → 21")
    widths(page)
    capture(page, folder, "replay")
    print("Keyboard navigation, isolated manual cockpit, TASK-07 A/B, JSON, final 23 vs 21 °C")


def archive(page, folder, name):
    with page.expect_download() as event:
        keyboard(page, "#suite-export")
    path = folder / (name + ".zip")
    event.value.save_as(path)
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        summary = json.loads(z.read("summary.json"))
        plan = json.loads(z.read("plan.json"))
        assert summary["plan_sha256"] == plan["plan_sha256"]
        assert summary["id"] == plan["id"] == page.url.split("#suite=")[1]
        ids = []
        for row in summary["rows"]:
            if not row["runs"]:
                assert row["status"] == "pending"
                continue
            assert [r["assistant"] for r in row["runs"]] == plan["config"]["assistants"]
            assert len({r["comparison_key"] for r in row["runs"]}) == 1
            for run_info in row["runs"]:
                key = run_info["run_id"]
                ids.append(key)
                report = json.loads(z.read("runs/" + key + ".json"))
                encoded = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
                assert sha256(encoded).hexdigest() == run_info["report_sha256"]
                assert report["comparison"]["kind"] == "dynamic_seed"
                assert report["comparison"]["strict_audio"] is False
                assert report["run_id"] == key and report["batch_id"] == row["batch_id"]
                assert report["config"]["user"]["seed"] == row["seed"]
                assert report["config_sha256"] == run_info["config_sha256"]
                assert report["provenance"]["source_sha256"] == plan["runtime"]["source_sha256"]
                assert run_info["aligned"] and run_info["replay"]["matches"]
        assert len(set(ids)) == len(ids) == len(z.namelist()) - 2
        assert len(ids) == summary["done"] * len(plan["config"]["assistants"])
    return summary, path


def queue(page, origin, folder):
    ui = page.locator
    keyboard(page, "nav a[href='/tasks']")
    expect(ui("#workspace")).to_be_enabled()
    keyboard(page, ".trial-actions a")
    expect(ui("#suite-setup")).to_be_enabled()
    expect(ui("#suite-size")).to_contain_text("18 次运行")
    expect(ui("#suite-cases input:checked")).to_have_count(9)
    ui("#suite-seeds").fill("0-20")
    expect(ui("#suite-run")).to_be_disabled()
    ui("#suite-seeds").fill("7,7")
    expect(ui("#suite-invalid")).to_contain_text("重复")
    ui("#suite-seeds").fill("7")
    widths(page)
    # Pause after an actual committed pair. The host may have already started the next one.
    with page.expect_response(lambda r: r.url.endswith("/units") and r.ok):
        keyboard(page, "#suite-run")
    keyboard(page, "#suite-pause")
    expect(ui("#suite-resume")).to_be_visible()
    partial, _ = archive(page, folder, "partial")
    assert 0 < partial["done"] < partial["total"]
    assert partial["gate"] == "pending"
    page.reload()
    expect(ui("#suite-resume")).to_be_visible()
    keyboard(page, "nav a[href='/']")
    expect(ui("#recent-suites a").first).to_contain_text("继续")
    expect(ui("#recent-runs a")).to_have_count(3)
    keyboard(page, "#recent-suites a:first-child")
    expect(ui("#suite-resume")).to_be_visible()
    expect(ui("#suite-changes")).to_be_hidden()
    ui("#suite-seeds").fill("8,9")
    expect(ui("#suite-changes")).to_contain_text("仍使用原配置")
    expect(ui("#suite-size")).to_contain_text("36 次运行")
    keyboard(page, "#suite-revert")
    expect(ui("#suite-seeds")).to_be_focused()
    expect(ui("#suite-seeds")).to_have_value("7")
    expect(ui("#suite-changes")).to_be_hidden()
    keyboard(page, "#suite-resume")
    expect(ui("#gate-status")).to_have_text("门禁通过", timeout=20000)
    expect(ui("#suite-progress-text")).to_have_text("9 / 9 组完成")
    url = page.url
    keyboard(page, ".skip")
    assert page.url == url
    expect(ui("#suite")).to_be_visible()
    complete, path = archive(page, folder, "suite")
    assert complete["arm_counts"] == {"passed": 15, "failed": 3}
    assert complete["counts"] == {"stable": 6, "expected_failure": 3}
    assert complete["rows"][:partial["done"]] == partial["rows"][:partial["done"]]
    assert complete["rows"][1]["dispatch"] == ["premature", "outdoors"]
    assert complete["gate"] == "passed"
    widths(page)
    capture(page, folder, "queue")
    before = ui("#suite-history button").count()
    with page.expect_file_chooser() as picker:
        keyboard(page, "#verify-archive")
    picker.value.set_files(path)
    expect(ui("#archive-result")).to_contain_text("已重放并核对 9/9 组 · 门禁通过", timeout=20000)
    expect(ui("#suite-history button")).to_have_count(before)
    ui("#suite-diff").check()
    expect(ui("#suite-rows tr:visible")).to_have_count(3)
    keyboard(page, "#suite-rows tr[data-index='6'] .issue-link")
    expect(ui("#timeline [aria-current=true]")).to_have_count(1)
    expect(ui("#timeline article[data-side='1'] [aria-current=true]")).to_contain_text("climate.driver")
    expect(ui("#timeline [aria-current=true]")).to_be_focused()
    ui("#turn").select_option("all")
    ui("#event-type").select_option("commit")
    ui("#event-search").fill("hvac")
    expect(ui("#timeline li[data-kind]")).to_have_count(3)
    keyboard(page, "#next-event")
    expect(ui("#timeline [aria-current=true]")).to_contain_text("hvac")
    keyboard(page, "#prev-event")
    expect(ui("#timeline [aria-current=true]")).to_contain_text("hvac")
    keyboard(page, "#clear-search")
    keyboard(page, "#back-suite")
    expect(ui("#suite-progress-text")).to_have_text("9 / 9 组完成")
    keyboard(page, "#suite-rows tr[data-index='7'] .issue-link")
    expect(ui("#timeline article[data-side='1'] [aria-current=true]")).to_contain_text("已绑定指代")
    expect(ui("#outcomes")).to_contain_text("未验证真实音频重叠")
    key = complete["rows"][7]["runs"][1]["run_id"]
    with zipfile.ZipFile(path) as z:
        ui("#report-file").set_input_files({"name": "from-suite.json", "mimeType": "application/json",
                                           "buffer": z.read("runs/" + key + ".json")})
    expect(ui("#run-a option:checked")).to_contain_text("from-suite.json")
    expect(ui("#outcomes .result-status")).to_have_text("失败")
    expect(ui("#outcomes [data-check-id='heard-reference']")).to_contain_text("失败")
    print("Pause, reload, resume, 9 groups / 18 aligned reports, 3 expected controls, ZIP re-import and event links")


def missing_window(page, origin, folder):
    ui = page.locator
    page.goto(origin + "/experiments")
    expect(ui("#setup")).to_be_enabled()
    keyboard(page, "#suite-view")
    expect(ui("#suite")).to_be_visible()
    ui("#suite-all").uncheck()
    ui("#suite-cases input[value=task-08]").check()
    expect(ui("#suite-run")).to_be_disabled()
    ui("#suite-gate").select_option("all_pass")
    ui("#suite-a").select_option("no-help")
    ui("#suite-b").select_option("")
    expect(ui("#suite-size")).to_contain_text("1 次运行")
    keyboard(page, "#suite-run")
    expect(ui("#gate-status")).to_have_text("门禁失败")
    expect(ui("#suite-export")).to_be_visible()
    summary, path = archive(page, folder, "not-triggered")
    ui("#archive-file").set_input_files(path)
    expect(ui("#archive-result")).to_contain_text("已重放并核对 1/1 组 · 门禁失败")
    assert summary["arm_counts"] == {"not_triggered": 1}
    expect(ui("#suite-rows")).to_contain_text("未触发")
    keyboard(page, "#suite-rows td:last-child a:first-child")
    expect(ui("#outcomes")).to_contain_text("未触发")
    expect(ui("#outcomes .result-status")).not_to_have_text("通过")
    print("No-help TASK-08 never exercised its interruption window. Gate blocked.")


def variant(page, origin, folder):
    ui = page.locator
    page.goto(origin)
    expect(ui("#recent-suites a")).to_have_count(2)
    expect(ui("#recent-suites a").first).to_contain_text("门禁失败")
    expect(ui("#recent-suites a").last).to_contain_text("门禁通过")
    expect(ui("#recent-runs a").first).to_contain_text("未触发")
    capture(page, folder, "recent")
    ui("#launch-task").select_option("task-04-withdraw")
    keyboard(page, "#open-task")
    expect(ui("#library")).to_have_value("variant/task-04-withdraw")
    expect(ui("#variant-list button")).to_have_attribute("aria-pressed", "true")
    expect(ui("#preset-choices button")).to_have_count(8)
    widths(page)
    keyboard(page, "#run")
    expect(ui("#interaction-summary")).to_contain_text("任务通过")
    expect(ui("#interaction-evidence")).to_contain_text("触发 3/3")
    keyboard(page, "#interaction-replay")
    expect(ui("#outcomes .result-status")).to_have_text("通过")
    expect(ui("#outcomes [data-check-id=withdraw-bound]")).to_contain_text("nb_home")
    print("Home launch picker, separate TASK-04 variant, confirmed restored candidate in replay")


def full_matrix(page, origin, folder, scratch):
    """Compare two independent runs by conditions and evidence, never by UUID or host latency."""
    ui = page.locator
    page.goto(origin + "/experiments#suite")
    expect(ui("#suite-setup")).to_be_enabled()
    ui("#suite-seeds").fill("0-19")
    expect(ui("#suite-size")).to_have_text("360 次运行")
    expect(ui("#suite-rows tr")).to_have_count(180)
    keyboard(page, "#suite-run")
    expect(ui("#gate-status")).to_have_text("门禁通过", timeout=180000)
    expect(ui("#suite-progress-text")).to_have_text("180 / 180 组完成")
    expect(ui("#suite-seeds")).to_have_value("0-19")
    ui("#suite-diff").check()
    expect(ui("#suite-rows tr:visible")).to_have_count(60)
    ui("#queue-seed").select_option("7")
    expect(ui("#suite-rows tr:visible")).to_have_count(3)
    ui("#queue-case").select_option("task-04-withdraw")
    expect(ui("#suite-rows tr:visible")).to_have_count(1)
    expect(ui("#queue-matches")).to_contain_text("显示 1 组")
    keyboard(page, "#suite-rows tr:visible .issue-link")
    checks = ui("#outcomes [data-check-id=withdraw-bound]")
    expect(checks).to_have_count(2)
    expect(checks.nth(0)).to_have_attribute("data-status", "passed")
    expect(checks.nth(1)).to_have_attribute("data-status", "failed")
    expect(ui("#timeline article[data-side='1'] [aria-current=true]")).to_be_focused()
    keyboard(page, "#back-suite")
    expect(ui("#suite-rows tr:visible")).to_have_count(1)
    expect(ui("#queue-seed")).to_have_value("7")
    expect(ui("#queue-case")).to_have_value("task-04-withdraw")
    expect(ui("#suite-diff")).to_be_checked()
    ui("#queue-case").select_option("")
    expect(ui("#suite-rows tr:visible")).to_have_count(3)
    widths(page)
    summary, path = archive(page, folder, "full-browser")
    assert summary["arm_counts"] == {"passed": 300, "failed": 60}
    assert summary["counts"] == {"stable": 120, "expected_failure": 60}
    ui("#archive-file").set_input_files(path)
    expect(ui("#archive-result")).to_contain_text("已重放并核对 180/180 组 · 门禁通过", timeout=120000)
    capture(page, folder, "full")
    cli = folder.absolute() / "full-cli.zip"
    subprocess.run([sys.executable, "-B", "-m", "cabin", "regression", "--seeds", "0-19",
                    "--runs-dir", str(scratch / "cli"), "--output", str(cli)], cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL, timeout=180)
    with zipfile.ZipFile(path) as web, zipfile.ZipFile(cli) as terminal:
        other = json.loads(terminal.read("summary.json"))
        assert summary["id"] != other["id"]
        assert summary["plan_sha256"] == other["plan_sha256"]
        assert len(other["rows"]) == 180
        for left, right in zip(summary["rows"], other["rows"]):
            for key in ("case", "seed", "dispatch", "gate", "status"):
                assert left[key] == right[key], (left["index"], key)
            assert len(left["runs"]) == len(right["runs"]) == 2
            for a, b in zip(left["runs"], right["runs"]):
                assert a["run_id"] != b["run_id"] and a["assistant"] == b["assistant"]
                one = json.loads(web.read("runs/" + a["run_id"] + ".json"))
                two = json.loads(terminal.read("runs/" + b["run_id"] + ".json"))
                for key in ("config", "comparison", "task", "initial_state", "final_state", "engine_events", "commits"):
                    assert one[key] == two[key], (left["case"], left["seed"], a["assistant"], key)
                for report in (one, two):
                    for event in report["timeline"]:
                        event.pop("elapsed_ms", None)
                assert one["timeline"] == two["timeline"], (left["case"], left["seed"], a["assistant"])
    print("Browser and independent CLI matched all 360 reports, including virtual time and commits.",
          summary["plan_sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    parser.add_argument("--artifacts", type=Path)
    parser.add_argument("--full-matrix", action="store_true", help="实跑 360 次，再与独立 CLI 批次逐份对照")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        folder = args.artifacts or Path(tmp)
        folder.mkdir(parents=True, exist_ok=True)
        browser = pw.chromium.launch(executable_path=args.chromium)
        page = browser.new_page(locale="zh-CN", viewport={"width": 1440, "height": 960})
        errors, external = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        page.on("response", lambda r: errors.append((r.url, r.status)) if r.status >= 400 else None)
        with serve(Path(tmp), user_config=None) as origin:
            def local(route):
                if route.request.url.startswith(origin + "/"):
                    route.continue_()
                else:
                    external.append(route.request.url)
                    route.abort()

            page.route("**/*", local)
            single(page, origin, folder)
            queue(page, origin, folder)
            missing_window(page, origin, folder)
            variant(page, origin, folder)
            if args.full_matrix:
                full_matrix(page, origin, folder, Path(tmp))
            assert not errors and not external, (errors, external)
            print("Chromium", browser.version, "320/390/768/885/1280/1440 px, no overflow, errors or external requests")
            browser.close()


if __name__ == "__main__":
    main()
