"""BrowserAdapter：我们定义的浏览器接口（观察 + 动作 + 断言）。

契约约束：PageSnapshot 的 index 是瞬态引用，observe→决策→执行→重观察
必须原子化，索引绝不跨观察复用。
"""
from playwright.sync_api import sync_playwright

from backend.contracts import PageSnapshot

# 枚举当前页面所有可交互元素（click/input/hover 使用同一份枚举逻辑，保证 index 语义一致）
_ENUM_JS = """
() => {
  const sel = 'button, a, input, select, textarea, label, [role]';
  const out = [];
  document.querySelectorAll(sel).forEach((el, i) => {
    const r = el.getBoundingClientRect();
    const visible = !!(r.width || r.height || el.getClientRects().length);
    const parent = el.closest('li, tr') || el.parentElement;
    out.push({
      index: i,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      role: el.getAttribute('role') || el.tagName.toLowerCase(),
      text: (el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.value ||
             (el.innerText || '').trim() || (el.textContent || '').trim()).slice(0, 80),
      placeholder: el.getAttribute('placeholder') || '',
      visible: visible,
      enabled: !el.disabled,
      checked: (el.type === 'checkbox' || el.type === 'radio') ? !!el.checked : null,
      parent_text: parent ? ((parent.innerText || '').trim()).slice(0, 60) : '',
      options: el.tagName.toLowerCase() === 'select'
        ? [...el.options].map(o => ({ value: o.value, text: o.text, selected: o.selected }))
        : []
    });
  });
  return out;
}
"""


class BrowserAdapter:
    """对浏览器的统一封装：observe / 动作 / 确定性断言。"""

    def __init__(self, headless: bool = True, base_url: str = "http://localhost:8000"):
        self.base_url = base_url
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=headless)
        self._context = self._browser.new_context()
        self.page = self._context.new_page()
        # 弹窗捕获：alert/confirm 自动处理并记录（弹窗文本是被测试行为的一部分）
        self.pending_dialogs: list[dict] = []
        self.page.on("dialog", self._on_dialog)
        # 新标签页自动跟随：target=_blank 点击后把焦点切到新 page
        self._context.on("page", self._on_new_page)

    def _on_dialog(self, dialog) -> None:
        try:
            msg = str(dialog.message)
        except Exception:
            msg = ""
        self.pending_dialogs.append({"type": dialog.type, "message": msg})
        try:
            dialog.accept()
        except Exception:
            pass

    def _on_new_page(self, page) -> None:
        """新标签页创建 → 自动跟随（Agent 不再对着旧页空转）。"""
        self.page = page
        page.on("dialog", self._on_dialog)

    # ── 观察 ──────────────────────────────────────
    def observe(self) -> PageSnapshot:
        """枚举当前页面交互元素，返回 PageSnapshot（index 只对本次有效）。

        body_text：页面正文全文（含非交互文本），供语义评估器判断页面语义。
        dialogs：自上次观察以来的弹窗（消耗性，读取后清空）。
        tabs：标签页数量与当前索引。
        """
        elements = self.page.evaluate(_ENUM_JS)
        body_text = self.page.evaluate(
            "() => document.body ? (document.body.innerText || '').slice(0, 3000) : ''"
        )
        dialogs = list(self.pending_dialogs)
        self.pending_dialogs.clear()
        pages = self._context.pages
        try:
            current_index = pages.index(self.page)
        except ValueError:
            current_index = 0
        return PageSnapshot(
            url=self.page.url,
            title=self.page.title(),
            elements=elements,
            body_text=body_text,
            dialogs=dialogs,
            tabs={"total": len(pages), "current_index": current_index},
        )

    # ── 动作 ──────────────────────────────────────
    def navigate(self, url: str) -> None:
        if url.startswith("/"):
            url = self.base_url + url
        self.page.goto(url, wait_until="load", timeout=15000)

    def click(self, element_id: int) -> None:
        self.page.evaluate("""(id) => {
            const els = [...document.querySelectorAll('button, a, input, select, textarea, label, [role]')];
            const el = els[id];
            if (!el) throw new Error('element ' + id + ' not found in current page');
            el.click();
        }""", element_id)
        self._settle()

    def input(self, element_id: int, text: str) -> None:
        """聚焦元素后用真实键盘输入（对 React 等受控组件可靠，替代 value setter）。"""
        self.page.evaluate("""(id) => {
            const els = [...document.querySelectorAll('button, a, input, select, textarea, label, [role]')];
            const el = els[id];
            if (!el) throw new Error('element ' + id + ' not found in current page');
            el.focus();
        }""", element_id)
        self.page.keyboard.insert_text(text)

    def press(self, key: str) -> None:
        """按键盘按键（真实 keydown/keyup，触发框架监听）：Enter/Escape/Tab/ArrowDown…"""
        self.page.keyboard.press(key)

    def hover(self, element_id: int) -> None:
        """悬停元素：真实鼠标移动到元素中心（触发 CSS :hover，显示悬停才出现的控件）。

        不可见元素（0×0）无法悬停 → 抛错，让 Agent 重新观察换可见目标。
        """
        box = self.page.evaluate("""(id) => {
            const els = [...document.querySelectorAll('button, a, input, select, textarea, label, [role]')];
            const el = els[id];
            if (!el) throw new Error('element ' + id + ' not found in current page');
            const r = el.getBoundingClientRect();
            if (!r.width && !r.height) throw new Error('element ' + id + ' is not visible (0x0)');
            return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
        }""", element_id)
        self.page.mouse.move(box["x"], box["y"])

    def dblclick(self, element_id: int) -> None:
        """双击元素（真实鼠标双击，触发 dblclick 事件：进入编辑模式等）。"""
        box = self.page.evaluate("""(id) => {
            const els = [...document.querySelectorAll('button, a, input, select, textarea, label, [role]')];
            const el = els[id];
            if (!el) throw new Error('element ' + id + ' not found in current page');
            const r = el.getBoundingClientRect();
            if (!r.width && !r.height) throw new Error('element ' + id + ' is not visible (0x0)');
            return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
        }""", element_id)
        self.page.mouse.dblclick(box["x"], box["y"])

    def select_option(self, element_id: int, value: str) -> None:
        """选中原生 <select> 的选项（value 或可见文本，原生控件确定性操作）。

        自定义下拉（combobox/listbox）不走这里——那是普通 click 流程。
        """
        self.page.evaluate("""(args) => {
            const els = [...document.querySelectorAll('button, a, input, select, textarea, label, [role]')];
            const el = els[args.id];
            if (!el) throw new Error('element ' + args.id + ' not found in current page');
            if (el.tagName.toLowerCase() !== 'select') {
                throw new Error('element ' + args.id + ' is not a <select>');
            }
            const matched = [...el.options].find(o => o.value === args.value || o.text === args.value);
            if (!matched) {
                throw new Error('option "' + args.value + '" not found in select options');
            }
            el.value = matched.value;
            el.dispatchEvent(new Event('change', { bubbles: true }));
        }""", {"id": element_id, "value": value})

    def scroll(self, direction: str = "down") -> None:
        amount = 600 if direction == "down" else -600
        self.page.evaluate("(d) => window.scrollBy(0, d)", amount)

    def wait(self, ms: int = 500) -> None:
        """等待页面/元素稳定（如异步渲染）。"""
        self.page.wait_for_timeout(ms)

    def screenshot(self, path: str) -> str:
        self.page.screenshot(path=path)
        return path

    def get_url(self) -> str:
        return self.page.url

    def _settle(self) -> None:
        """动作后等待页面稳定：若触发了导航（URL 变化）则等新页面 load，超时快速跳过。

        不能只调 wait_for_load_state：动作是 evaluate 里的 DOM click，导航尚未开始时
        页面已处于 load 态，该调用会立即返回而等不到新页面（见 d1 诊断）。
        """
        prev_url = self.page.url
        try:
            self.page.wait_for_function(
                "(prev) => window.location.href !== prev",
                arg=prev_url,
                timeout=3000,
            )
            self.page.wait_for_load_state("load", timeout=3000)
        except Exception:
            pass

    # ── 确定性断言（供 Evaluator 使用，不经过 LLM）──
    def assert_url_contains(self, part: str) -> bool:
        return part in self.page.url

    def assert_text_visible(self, text: str) -> bool:
        try:
            self.page.get_by_text(text, exact=False).first.wait_for(state="visible", timeout=5000)
            return True
        except Exception:
            return False

    def assert_element_visible(self, role: str, name: str) -> bool:
        try:
            self.page.get_by_role(role, name=name).first.wait_for(state="visible", timeout=5000)
            return True
        except Exception:
            return False

    def close(self) -> None:
        try:
            self._browser.close()
        finally:
            self._pw.stop()
