"""Browser smoke test: creates and deletes its own temporary database. Never uses the real one."""
from pathlib import Path
import json
import os, sys, subprocess, tempfile, socket, time, urllib.request
def workflow():
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"),args=["--no-sandbox"])
        page=browser.new_page(viewport={"width":1440,"height":900})
        errors=[]
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("dialog",lambda d:d.accept())
        page.goto("http://127.0.0.1:8000")
        page.get_by_text("本地数据库已连接").wait_for()
        page.get_by_role("button",name="原著溯源").click()
        page.get_by_role("button",name="新增出处").click()
        page.get_by_label("来源名称").fill("浏览器测试出处")
        page.get_by_label("章节编号").fill("1")
        page.get_by_role("button",name="保存出处").click()
        page.get_by_role("status").get_by_text("出处已保存",exact=False).wait_for()
        page.get_by_role("button",name="职业",exact=True).click()
        page.get_by_role("button",name="新增资料").click()
        page.get_by_label("名称",exact=True).fill("浏览器原创职业")
        page.get_by_role("button",name="保存资料").click()
        page.get_by_role("status").get_by_text("资料已保存",exact=False).wait_for()
        page.get_by_role("button",name="人物",exact=True).click()
        page.get_by_role("button",name="新增资料").click()
        page.get_by_label("名称",exact=True).fill("浏览器原创人物")
        page.get_by_label("别名（逗号分隔）").fill("测试别名")
        page.get_by_label("背景故事").fill("测试背景")
        page.get_by_role("button",name="整条资料出处",exact=False).click()
        page.get_by_label("来源",exact=True).select_option(label="浏览器测试出处 第1章")
        page.get_by_role("button",name="添加关联",exact=False).click()
        page.get_by_label("目标资料").select_option(label="浏览器原创职业（职业）")
        page.get_by_placeholder("关系类型，如 掌握").fill("拥有职业")
        page.get_by_role("button",name="保存资料").click()
        page.get_by_role("status").get_by_text("资料已保存",exact=False).wait_for()
        page.get_by_label("名称",exact=True).fill("修改后人物")
        page.get_by_role("button",name="保存资料").click()
        page.get_by_text("v2 · 有效").wait_for()
        page.get_by_text("历史版本",exact=True).click()
        page.get_by_role("row").filter(has_text="v1").get_by_role("button",name="回滚").click()
        page.get_by_text("回滚差异预览",exact=False).wait_for()
        page.get_by_role("button",name="确认回滚",exact=True).click()
        page.get_by_text("v3 · 有效").wait_for()
        assert page.get_by_label("名称",exact=True).input_value()=="浏览器原创人物"
        page.get_by_role("button",name="返回列表").click()
        page.get_by_placeholder("搜索名称、别名或简介").fill("测试别名")
        page.get_by_text("浏览器原创人物",exact=True).wait_for()
        page.get_by_role("button",name="备份与数据").click()
        page.get_by_role("button",name="立即备份").click()
        page.get_by_text("备份已创建",exact=False).wait_for()
        with page.expect_download() as info: page.get_by_role("button",name="导出 JSON").click()
        f=info.value.path()
        page.get_by_label("导入 JSON").set_input_files(str(f))
        page.get_by_text("导入成功",exact=False).wait_for()
        page.get_by_role("button",name="完整性检查").click()
        page.get_by_text("数据库完整性检查通过",exact=False).wait_for()
        page.get_by_role("button",name="恢复",exact=True).first.click()
        page.get_by_text("恢复成功",exact=False).wait_for()
        page.get_by_role("button",name="总览").click()
        page.screenshot(path=os.path.join(tempfile.gettempdir(),"hms-dashboard.png"))
        assert not errors,errors
        print("PASS: Chromium UI workflows, no page errors")
        browser.close()

if __name__=="__main__":
    from playwright.sync_api import sync_playwright
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1",8000))==0:
            raise SystemExit("Close the running HMS server before testing.")
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(__file__).resolve().parents[1]
        env={**os.environ,"PYTHONUTF8":"1","HMS_DATA_DIR":tmp}
        proc=subprocess.Popen([sys.executable,"-m","uvicorn","backend.app.main:app","--host","127.0.0.1","--port","8000"],cwd=root,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if proc.poll() is not None: raise RuntimeError("Test server failed")
                try:
                    with urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=.5) as response:
                        health = json.load(response)
                except OSError:
                    time.sleep(.1)
                    continue
                if health["data_mode"] != "custom" or Path(health["data_dir"]).resolve() != Path(tmp).resolve():
                    raise RuntimeError("Unexpected test data directory")
                break
            else: raise RuntimeError("Test server timeout")
            workflow()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
