"""Targeted browser check for actual data-path display; temporary data only."""
from pathlib import Path
import json
import os, subprocess, sys, tempfile, socket, time, urllib.request

ROOT=Path(__file__).resolve().parents[1]
if __name__=="__main__":
    from playwright.sync_api import sync_playwright
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1",8000))==0:
            raise SystemExit("Close HMS on port 8000 before this test")
    with tempfile.TemporaryDirectory() as temp:
        env={**os.environ,"PYTHONUTF8":"1","HMS_DATA_DIR":temp}
        proc=subprocess.Popen([sys.executable,"-m","uvicorn","backend.app.main:app",
            "--host","127.0.0.1","--port","8000"],cwd=ROOT,env=env,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if proc.poll() is not None: raise RuntimeError("test server failed")
                try:
                    with urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=.5) as response:
                        health = json.load(response)
                except OSError:
                    time.sleep(.1)
                    continue
                if health["data_mode"] != "custom" or Path(health["data_dir"]).resolve() != Path(temp).resolve():
                    raise RuntimeError("Unexpected test data directory")
                break
            else: raise RuntimeError("health timeout")
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"),args=["--no-sandbox"])
                page=browser.new_page()
                page.goto("http://127.0.0.1:8000")
                page.get_by_text("本地数据库已连接").wait_for()
                page.get_by_role("button",name="系统设置").click()
                page.get_by_text("数据模式：自定义 / 测试目录").wait_for()
                page.get_by_text("当前数据目录："+str(Path(temp).resolve()),exact=True).wait_for()
                page.get_by_text("Character Engine 0.5.0-dev · 本地 SQLite · 简体中文").wait_for()
                browser.close()
                print("PASS: actual data directory and mode in browser")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
