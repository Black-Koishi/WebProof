import unittest

from backend.infra.browser_adapter import BrowserAdapter


class FakeElementHandle:
    def __init__(self, box):
        self.box = box
        self.disposed = False

    def as_element(self):
        return self

    def bounding_box(self):
        return self.box

    def dispose(self):
        self.disposed = True


class FakeFrame:
    def __init__(self, box):
        self.handle = FakeElementHandle(box)

    def evaluate_handle(self, _script, _local_id):
        return self.handle

    def evaluate(self, _script, _local_id):
        box = self.handle.box
        return {
            "x": box["x"] + box["width"] / 2,
            "y": box["y"] + box["height"] / 2,
        }


class FakeMouse:
    def __init__(self):
        self.clicks = []

    def click(self, x, y, **kwargs):
        self.clicks.append((x, y, kwargs))


class FakePage:
    def __init__(self, width=800, height=600):
        self.width = width
        self.height = height
        self.mouse = FakeMouse()

    def evaluate(self, _script):
        return {"width": self.width, "height": self.height}


def make_adapter(box):
    adapter = BrowserAdapter.__new__(BrowserAdapter)
    adapter.page = FakePage()
    adapter._element_frames = {7: (FakeFrame(box), 0)}
    adapter._settle = lambda: None
    return adapter


class BrowserAdapterViewportTest(unittest.TestCase):
    def test_click_rejects_element_fully_outside_current_viewport(self):
        adapter = make_adapter({"x": 80, "y": 880, "width": 80, "height": 40})

        with self.assertRaisesRegex(RuntimeError, "视口外"):
            adapter.click(7)

        self.assertEqual(adapter.page.mouse.clicks, [])

    def test_click_uses_visible_intersection_for_partially_visible_element(self):
        adapter = make_adapter({"x": 100, "y": 580, "width": 80, "height": 40})

        adapter.click(7)

        self.assertEqual(adapter.page.mouse.clicks, [(140, 590, {})])


if __name__ == "__main__":
    unittest.main()
