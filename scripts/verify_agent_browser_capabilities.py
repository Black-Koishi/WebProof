"""Deterministic browser verification for the local mixed evaluation fixtures."""
from backend.infra.browser_adapter import BrowserAdapter


BASE_URL = "http://127.0.0.1:8000"


def find(snapshot, text, *, tag=None, element_type=None):
    for element in snapshot.elements:
        haystack = f"{element.text} {element.accessible_name} {element.placeholder}"
        if text in haystack and (tag is None or element.tag == tag) and (
            element_type is None or element.type == element_type
        ):
            return element.index
    raise AssertionError(f"找不到元素：{text}")


def main() -> None:
    browser = BrowserAdapter(headless=True, base_url=BASE_URL)
    try:
        browser.navigate("/eval.html#canvas")
        snapshot = browser.observe()
        assert snapshot.page_info["canvas_count"] == 1
        assert snapshot.viewport["width"] > 0
        assert any(element.bbox is not None for element in snapshot.elements)
        assert len(browser.annotated_screenshot_base64()) > 1000
        canvas = browser.page.locator("#target-canvas").bounding_box()
        viewport = snapshot.viewport
        browser.click_at(
            (canvas["x"] + canvas["width"] * 0.5) / viewport["width"],
            (canvas["y"] + canvas["height"] * 0.5) / viewport["height"],
        )
        assert browser.assert_text_visible("Canvas 目标命中")

        browser.navigate("/eval.html#drag")
        snapshot = browser.observe()
        source = browser.page.locator("#blue-box").bounding_box()
        target = browser.page.locator("#drop-zone").bounding_box()
        viewport = snapshot.viewport
        browser.drag_path([
            {"x": (source["x"] + source["width"] / 2) / viewport["width"],
             "y": (source["y"] + source["height"] / 2) / viewport["height"]},
            {"x": (target["x"] + target["width"] / 2) / viewport["width"],
             "y": (target["y"] + target["height"] / 2) / viewport["height"]},
        ])
        assert browser.assert_text_visible("拖拽成功")

        browser.navigate("/eval.html#color")
        snapshot = browser.observe()
        browser.click(find(snapshot, "蓝色方块", tag="button"))
        assert browser.assert_text_visible("已选择蓝色")

        browser.navigate("/eval.html#slider")
        snapshot = browser.observe()
        slider = find(snapshot, "数值滑块", tag="input", element_type="range")
        browser.press(" ".join(["ArrowRight"] * 11), element_id=slider)
        assert browser.assert_text_visible("滑块值：75")

        browser.navigate("/eval.html#upload")
        snapshot = browser.observe()
        browser.upload(find(snapshot, "选择文本文件", tag="input", element_type="file"), "hello agent")
        assert browser.assert_text_visible("文件内容：hello agent")

        browser.navigate("/eval.html#dialog")
        snapshot = browser.observe()
        browser.click(find(snapshot, "删除记录", tag="button"))
        assert browser.assert_text_visible("已确认删除")

        browser.navigate("/eval.html#dynamic")
        snapshot = browser.observe()
        browser.click(find(snapshot, "加载内容", tag="button"))
        browser.wait(600)
        assert browser.assert_text_visible("动态内容已加载")

        browser.navigate("/eval.html#tabs")
        snapshot = browser.observe()
        browser.click(find(snapshot, "在新标签页打开详情", tag="a"))
        browser.wait(300)
        assert browser.assert_text_visible("新标签页验证成功")
        print("browser capability verification: PASS")
    finally:
        browser.close()


if __name__ == "__main__":
    main()
