"""Exercise the shared form and batch flows with a temporary Windows test server."""
from tests.test_character_ui import BASE, main


def workflow(page):
    page.set_default_timeout(8000)
    page.goto(BASE)
    page.get_by_role("button",name="副职业",exact=True).click()
    page.get_by_label("副职业 ID").fill("browser_trade")
    page.get_by_label("副职业名称").fill("浏览器工匠")
    page.get_by_label("副职业等级上限").fill("12")
    page.get_by_role("button",name="添加成长阶段").click()
    page.get_by_label("成长阶段名称").fill("入门")
    page.get_by_role("button",name="保存副职业",exact=True).click()
    page.get_by_text("副职业已保存",exact=True).wait_for()
    page.reload()
    page.get_by_role("button",name="副职业",exact=True).click()
    page.get_by_label("编辑已有职业").select_option("browser_trade")
    page.get_by_label("成长阶段名称").wait_for()
    assert page.get_by_label("成长阶段名称").input_value()=="入门"

    def upload(revision, cap):
        csv = f"id,name,revision,max_level\nbrowser_trade,浏览器工匠,{revision},{cap}\n"
        page.get_by_label("副职业文件").set_input_files({
            "name":"test.csv", "mimeType":"text/csv", "buffer":csv.encode(),
        })
        page.get_by_role("button",name="预览副职业导入").click()

    upload(0, 13)
    page.get_by_text("版本已更新",exact=False).wait_for()
    assert page.get_by_role("button",name="确认写入副职业批次").count()==0
    upload(1, 14)
    page.get_by_text("批次预览",exact=False).wait_for()
    page.get_by_text("更新 1",exact=False).wait_for()
    assert page.get_by_label("副职业等级上限").input_value()=="12"
    page.once("dialog",lambda dialog: dialog.accept())
    page.get_by_role("button",name="确认写入副职业批次").click()
    page.get_by_text("批次已写入",exact=False).wait_for()
    page.reload()
    page.get_by_role("button",name="副职业",exact=True).click()
    page.get_by_label("编辑已有职业").select_option("browser_trade")
    page.wait_for_function("document.querySelector('input[disabled][value=browser_trade]') !== null")
    assert page.get_by_label("副职业等级上限").input_value()=="14"
    print("PASS: secondary form, CSV preview, stale conflict, commit and reload")


if __name__ == "__main__":
    main(workflow)
