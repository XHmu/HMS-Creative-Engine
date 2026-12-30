"""Exercise the real route editor with the existing disposable Chromium harness."""
import json
import tempfile
from pathlib import Path

from tests.test_character_ui import main


def workflow(page):
    page.set_default_timeout(8000)
    errors=[]
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("http://127.0.0.1:8000")
    page.get_by_role("button",name="职业",exact=True).click()
    page.get_by_role("button",name="新增资料").click()
    page.get_by_label("名称",exact=True).fill("测试路线")
    page.get_by_role("button",name="保存资料",exact=True).click()
    routes=page.get_by_role("region",name="职业路线编辑器")
    routes.get_by_role("button",name="复制机械系结构").click()
    routes.get_by_role("button",name="待补职阶",exact=True).first.click()
    routes.get_by_label("职阶名称").fill("测试起点")
    routes.get_by_label("占位节点").uncheck()
    routes.get_by_label("等级上限").fill("10")
    endpoint=routes.locator(".route-node").filter(has_text="测试起点")
    box=endpoint.bounding_box()
    page.mouse.move(box["x"]+45,box["y"]+12)
    page.mouse.down()
    page.mouse.move(box["x"]+85,box["y"]+30,steps=5)
    page.mouse.up()
    assert endpoint.bounding_box()["x"]>box["x"]
    routes.get_by_role("button",name="添加职阶节点").click()
    routes.get_by_label("职阶名称").fill("测试解锁")
    routes.get_by_label("等级上限").fill("30")
    routes.get_by_label("连线类型",exact=True).select_option("unlock")
    # The freshly added node is visible near the left side after scrolling into view.
    routes.get_by_label("画布缩放").press("Home")
    target=routes.locator(".route-node").filter(has_text="测试解锁")
    target.scroll_into_view_if_needed()
    source=endpoint.get_by_role("button",name="从 测试起点 连线")
    source.scroll_into_view_if_needed()
    start=source.bounding_box()
    end=target.bounding_box()
    page.mouse.move(start["x"]+start["width"]/2,start["y"]+start["height"]/2)
    page.mouse.down()
    page.mouse.move(end["x"]+end["width"]/2,end["y"]+end["height"]/2,steps=8)
    page.mouse.up()
    routes.locator(".route-wire.unlock").wait_for(state="attached")
    routes.get_by_role("button",name="保存路线").click()
    routes.get_by_role("status").get_by_text("路线已保存").wait_for()
    page.reload()
    page.get_by_role("button",name="职业",exact=True).click()
    page.get_by_role("row").filter(has_text="测试路线").get_by_role("button",name="查看 / 编辑").click()
    routes.locator(".route-node").filter(has_text="测试解锁").wait_for()
    assert routes.locator(".route-wire.branch").count()==3
    assert routes.locator(".route-wire.merge").count()==3
    assert routes.locator(".route-wire.unlock").count()==1
    assert routes.locator(".route-marker").count()==2
    with page.expect_download() as download:
        routes.get_by_role("button",name="导出路线 JSON").click()
    exported=json.loads(Path(download.value.path()).read_text(encoding="utf8"))
    assert len(exported["directions"])==3 and len(exported["nodes"])==9
    assert next(n for n in exported["nodes"] if n["name"]=="测试起点")["x"]>45
    with tempfile.TemporaryDirectory() as stage:
        file=Path(stage)/"route.json"
        file.write_text(json.dumps(exported,ensure_ascii=False),encoding="utf8")
        routes.get_by_label("导入路线 JSON").set_input_files(file)
        routes.get_by_role("status").get_by_text("导入预览已载入",exact=False).wait_for()
    assert not errors, errors
    print("PASS: route drag, link, save/reload, template structure, and JSON import/export")


if __name__ == "__main__":
    main(workflow)
