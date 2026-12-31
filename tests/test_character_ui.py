"""Windows Chromium smoke test for the character detail workflow."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8000"


def browser_workflow(page):
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    assert page.request.post(BASE + "/api/mechanics/attributes", data={"key":"strength","name":"测试力量"}).ok
    page.goto(BASE)
    page.get_by_role("button", name="人物", exact=True).click()
    page.get_by_role("button", name="新增资料").click()
    page.get_by_label("名称", exact=True).fill("浏览器人物")
    page.get_by_role("button", name="保存资料").click()
    page.get_by_role("heading", name="人物总览与历史快照").wait_for()
    page.get_by_text("记录新快照", exact=True).click()
    for chapter, total in (("232", "59"), ("233", "60")):
        page.get_by_label("章节", exact=True).fill(chapter)
        page.get_by_label("快照名称").fill("面板" + chapter)
        page.get_by_label("人物总等级").fill(total)
        snapshot = page.get_by_text("记录新快照", exact=True).locator("..")
        snapshot.get_by_role("button", name="添加属性行").click()
        snapshot.get_by_label("属性", exact=True).select_option(label="测试力量")
        snapshot.get_by_label("数值状态").select_option("known")
        snapshot.get_by_label("数值",exact=True).fill(total)
        snapshot.get_by_label("证据等级").fill("测试证据")
        page.get_by_role("button", name="保存章节快照").click()
        page.get_by_text("人物总等级 " + total, exact=True).wait_for()
    page.get_by_label("对比章节").select_option(label="第 232 章 · 面板232")
    page.get_by_text("快照差异", exact=True).wait_for()
    page.get_by_role("row").filter(has_text="人物总等级").get_by_text("59", exact=True).wait_for()
    page.get_by_label("新记录章节").fill("234")
    page.get_by_label("新记录名称").fill("对比另存")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button",name="从对比快照另存").click()
    page.get_by_text("已从对比快照保存新记录").wait_for()
    page.get_by_label("查看章节").select_option(label="第 232 章 · 面板232")
    page.get_by_text("人物总等级 59", exact=True).wait_for()
    page.get_by_label("事件类型").select_option("race_evolution")
    page.get_by_label("发生章节").fill("233")
    page.get_by_label("变化前", exact=True).fill("旧测试种族")
    page.get_by_label("变化后", exact=True).fill("新测试种族")
    page.get_by_role("button", name="保存成长事件").click()
    page.get_by_text("成长事件已记录").wait_for()
    page.get_by_text("成长事件时间线", exact=True).click()
    page.get_by_text("第 233 章 · 种族进化", exact=False).click()
    page.locator("pre").filter(has_text="新测试种族").first.wait_for()
    page.get_by_text("属性计算明细", exact=True).click()
    with page.expect_request(lambda request: request.url.endswith("/calculate")) as capture:
        page.get_by_role("button", name="预览属性计算").click()
    assert capture.value.post_data_json["confirmed_secondary_ids"] == []
    page.get_by_text("暂无可计算属性", exact=False).wait_for()
    page.get_by_role("button", name="原著资料导入").click()
    verified = json.loads((ROOT / "docs/canon/han-xiao-233.json").read_text(encoding="utf8"))
    verified["records"][0]["source"]["verification_status"] = "verified"
    page.get_by_label("候选 JSON").set_input_files({
        "name":"verified-test.json", "mimeType":"application/json",
        "buffer":json.dumps(verified).encode("utf8"),
    })
    page.get_by_role("button", name="预览导入").click()
    page.get_by_text("来源核验状态 已核验", exact=True).wait_for()
    page.get_by_text("可作为已确认原著事实（其明确记载的数值）", exact=True).wait_for()
    page.get_by_label("候选 JSON").set_input_files(ROOT / "docs/canon/han-xiao-233.json")
    page.get_by_role("button", name="预览导入").click()
    page.get_by_text("预览结果 · 新增 1", exact=False).wait_for()
    page.get_by_text("作者人物卡（作品卡） · 主角人物卡", exact=False).wait_for()
    page.get_by_text("力量 83 · A 级 · 原始记录", exact=True).wait_for()
    page.get_by_text("来源核验状态 已转录，待核对原始来源", exact=True).wait_for()
    page.get_by_text("仅作候选参考，不能作为已确认原著事实", exact=True).wait_for()
    page.get_by_text("体力 4245/4245 · A 级 · 原始记录 · 公式待核实", exact=True).wait_for()
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="确认写入").click()
    page.get_by_text("已提交 · 新增 1", exact=False).wait_for()
    page.get_by_role("button", name="预览导入").click()
    page.get_by_text("重复 1", exact=False).wait_for()
    candidate = verified["records"][0]
    candidate.update(data_id="browser_verified", character_id="browser_verified", original_name="核验测试人物")
    candidate["source"]["id"] = "browser_verified_source"
    stamina = next(row for row in candidate["snapshot"]["attributes"] if row["attribute_id"]=="stamina")
    stamina.update(status="derived", evidence_level="B", derivation="合成计算前提")
    page.get_by_label("候选 JSON").set_input_files({
        "name":"verified-input-test.json", "mimeType":"application/json",
        "buffer":json.dumps(verified).encode("utf8"),
    })
    page.get_by_role("button", name="预览导入").click()
    page.get_by_text("预览结果 · 新增 1", exact=False).wait_for()
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="确认写入").click()
    page.get_by_text("已提交 · 新增 1", exact=False).wait_for()
    page.get_by_role("button", name="人物", exact=True).click()
    page.get_by_role("row").filter(has_text="核验测试人物").get_by_role("button", name="查看 / 编辑").click()
    page.get_by_role("row").filter(has_text="测试力量").get_by_role("button", name="引用属性值").click()
    page.get_by_role("row").filter(has_text="体力").get_by_role("button", name="引用最大值").click()
    page.get_by_text("属性计算明细", exact=True).click()
    page.get_by_role("button", name="预览属性计算").click()
    page.get_by_text("A 级 · 原著明确记载 · 原著输入", exact=False).wait_for()
    page.get_by_text("B 级 · 数学推导 · 推导输入", exact=False).wait_for()
    page.get_by_text("合成计算前提", exact=False).last.wait_for()
    assert not errors, errors


def main(workflow=browser_workflow):
    from playwright.sync_api import sync_playwright

    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", 8000)) == 0:
            raise RuntimeError("请先释放 8000 端口")
    with tempfile.TemporaryDirectory() as temp:
        env = {**os.environ, "HMS_DATA_DIR": temp, "PYTHONUTF8": "1"}
        proc = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "backend.app.main:app",
                                 "--host", "127.0.0.1", "--port", "8000"], cwd=ROOT, env=env)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("测试服务启动失败")
                try:
                    with urlopen(BASE + "/api/health", timeout=.5) as response:
                        health = json.load(response)
                except OSError:
                    time.sleep(.1)
                    continue
                assert health["data_mode"] == "custom"
                assert Path(health["data_dir"]).resolve() == Path(temp).resolve()
                assert health["version"] == "0.7.0-dev"
                break
            else:
                raise RuntimeError("测试服务未就绪")
            with sync_playwright() as playwright:
                with playwright.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH")) as browser:
                    workflow(browser.new_page())
            print("PASS: character snapshots, comparison, growth timeline and calculation UI")
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    main()
