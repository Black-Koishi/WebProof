"""BrowserAdapter：我们定义的浏览器接口（观察 + 动作 + 断言）。

契约约束：PageSnapshot 的 index 是瞬态引用，observe→决策→执行→重观察
必须原子化，索引绝不跨观察复用。
"""
from playwright.sync_api import sync_playwright

from backend.contracts import PageSnapshot

# 枚举/执行共用的交互元素选择器（白名单基础；完整判定见 _INIT_JS 的 __agentCollect）
_SEL = 'button, a, input, select, textarea, label, img, [role]'

# 页面加载前注入：①监听器追踪（任何被 JS 绑定事件的元素都可操作，
# 不限 tag）②通用可交互元素收集（白名单 + 事件属性/tabindex/contenteditable/
# draggable/监听器标记）——执行与枚举共用同一收集逻辑，保证 index 一致
_INIT_JS = """
window.__agentListeners = new WeakSet();
const __origAdd = EventTarget.prototype.addEventListener;
EventTarget.prototype.addEventListener = function(type, ...rest) {
  try {
    if (typeof type === 'string' &&
        ['click','mousedown','mouseup','dblclick','input','change','submit',
         'keydown','keyup','focus','dragstart','drop','pointerdown',
         'touchstart','contextmenu','mouseover','mouseenter'].includes(type) &&
        this instanceof Element) {
      window.__agentListeners.add(this);
    }
  } catch (e) {}
  return __origAdd.call(this, type, ...rest);
};
window.__agentCollect = function(sel) {
  const els = [];
  const seen = new Set();
  document.querySelectorAll(sel).forEach((el) => { seen.add(el); els.push(el); });
  const skip = new Set(['script','style','meta','link','br','hr','noscript',
                        'template','title','head','html','body']);
  document.querySelectorAll('body *').forEach((el) => {
    if (seen.has(el) || skip.has(el.tagName.toLowerCase())) return;
    // 任意内联事件属性（onclick/oncontextmenu/onkeydown…）→ 可交互
    let hasInlineHandler = false;
    for (const a of el.attributes) {
      if (a.name.startsWith('on')) { hasInlineHandler = true; break; }
    }
    if (hasInlineHandler || el.hasAttribute('tabindex') ||
        el.hasAttribute('contenteditable') ||
        el.getAttribute('draggable') === 'true' ||
        (window.__agentListeners && window.__agentListeners.has(el))) {
      els.push(el);
    }
  });
  return els;
};
"""

# 枚举当前页面所有可交互元素（click/input/hover 使用同一份枚举逻辑，保证 index 语义一致）
_ENUM_JS = """
() => {
  const sel = '__SEL__';
  const out = [];
  window.__agentCollect(sel).forEach((el, i) => {
    const r = el.getBoundingClientRect();
    const visible = !!(r.width || r.height || el.getClientRects().length);
    const parent = el.closest('li, tr') || el.parentElement;
    out.push({
      index: i,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      role: el.getAttribute('role') || el.tagName.toLowerCase(),
      text: (el.getAttribute('aria-label') || el.getAttribute('alt') || el.value ||
             el.getAttribute('placeholder') ||
             (el.innerText || '').trim() || (el.textContent || '').trim()).slice(0, 80),
      placeholder: el.getAttribute('placeholder') || '',
      visible: visible,
      enabled: !el.disabled,
      checked: (el.type === 'checkbox' || el.type === 'radio') ? !!el.checked : null,
      parent_text: parent ? ((parent.innerText || '').trim()).slice(0, 60) : '',
      options: el.tagName.toLowerCase() === 'select'
        ? [...el.options].map(o => ({ value: o.value, text: o.text, selected: o.selected }))
        : [],
      viewport: (() => {
        const vh = window.innerHeight;
        const cy = r.top + r.height / 2;
        if (cy < -vh || cy > vh * 2) return 'far';
        if (cy < 0 || cy > vh) return 'near';
        return 'in';
      })()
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
        # 页面加载前注入监听器追踪 + 通用元素收集（覆盖所有新页面/标签/iframe）
        self._context.add_init_script(_INIT_JS)
        self.page = self._context.new_page()
        self._element_frames: dict[int, object] = {}  # index → frame（每次 observe 刷新）
        # 弹窗捕获：alert/confirm 自动处理并记录（弹窗文本是被测试行为的一部分）
        self.pending_dialogs: list[dict] = []
        self._dialog_policy = "accept"  # 一次性策略：click 可带 dialog_response 覆盖
        self.page.on("dialog", self._on_dialog)
        # 新标签页自动跟随：target=_blank 点击后把焦点切到新 page
        self._context.on("page", self._on_new_page)

    def _on_dialog(self, dialog) -> None:
        try:
            msg = str(dialog.message)
        except Exception:
            msg = ""
        policy = self._dialog_policy
        self._dialog_policy = "accept"  # 一次性策略，用后重置
        try:
            if dialog.type == "prompt" and policy not in ("accept", "dismiss"):
                # prompt 弹窗：策略文本 = 要输入的内容
                dialog.accept(policy)
                handled = f"accepted({policy[:30]})"
            elif policy == "dismiss":
                dialog.dismiss()
                handled = "dismissed"
            else:
                dialog.accept()
                handled = "accepted(empty)" if dialog.type == "prompt" else "accepted"
        except Exception:
            handled = "error"
        self.pending_dialogs.append({"type": dialog.type, "message": msg, "handled": handled})

    def set_dialog_policy(self, policy: str) -> None:
        """为下一次弹窗设置响应策略（accept/dismiss），一次性生效。"""
        self._dialog_policy = policy

    def _on_new_page(self, page) -> None:
        """新标签页创建 → 自动跟随（Agent 不再对着旧页空转）。"""
        self.page = page
        page.on("dialog", self._on_dialog)

    # ── 观察 ──────────────────────────────────────
    def observe(self) -> PageSnapshot:
        """枚举全部 frame 的交互元素，返回 PageSnapshot（index 只对本次有效）。

        - 多 frame（iframe）：遍历 page.frames 逐 frame 枚举，index 全局连续，
          元素带 frame_id；frame 映射存 self._element_frames 供执行层定位。
        - body_text：合并各 frame 正文（语义评估器依据）。
        - dialogs：自上次观察以来的弹窗（消耗性，读取后清空）。
        - page_info：页面概览（元素总数/滚动位置/上下还有几屏）。
        """
        all_elements: list[dict] = []
        frame_map: dict[int, tuple] = {}  # 全局 index → (frame, frame 内局部 index)
        idx = 0
        body_parts: list[str] = []
        for fi, frame in enumerate(self.page.frames):
            try:
                els = frame.evaluate(_ENUM_JS.replace("__SEL__", _SEL))
            except Exception:
                continue  # 跨源 frame 偶发不可访问时跳过该 frame
            for local_i, el in enumerate(els):
                el["index"] = idx
                el["frame_id"] = fi
                frame_map[idx] = (frame, local_i)
                idx += 1
                all_elements.append(el)
            cap = 3000 if fi == 0 else 500
            try:
                full_text = frame.evaluate(
                    "() => document.body ? (document.body.innerText || '') : ''"
                )
                if full_text:
                    # 头部 + 尾部取样（大页面全文超长时，滚动后前段不变、
                    # 尾部变化——保证 LLM 能看到深处内容与滚动效果）
                    text = full_text if len(full_text) <= cap else (
                        full_text[:cap // 2] + "\n…（中部省略）…\n" + full_text[-cap // 2:]
                    )
                    body_parts.append(f"[frame {fi}] {text}")
            except Exception:
                pass
        self._element_frames = frame_map

        page_info = self.page.evaluate("""() => {
            const vh = window.innerHeight || 1;
            const sy = window.scrollY;
            const total = Math.max(
                document.documentElement.scrollHeight,
                document.body ? document.body.scrollHeight : 0
            );
            const sel = '__SEL__';
            return {
                interactive_total: document.querySelectorAll(sel).length,
                scroll_y: Math.round(sy),
                viewports_above: +(sy / vh).toFixed(1),
                viewports_below: Math.max(0, +((total - sy - vh) / vh).toFixed(1)),
                scrollable: total > vh + 50,
                text_len: document.body ? document.body.innerText.length : 0,
            };
        }""".replace("__SEL__", _SEL))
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
            elements=all_elements,
            body_text="\n".join(body_parts)[:3000],
            dialogs=dialogs,
            tabs={"total": len(pages), "current_index": current_index},
            page_info=page_info,
        )

    def _frame_for(self, element_id: int):
        """按全局 index 找 (frame, frame 内局部 index)；瞬态映射，仅本次快照有效。"""
        entry = self._element_frames.get(element_id)
        if entry is None:
            raise KeyError(f"element {element_id} not found in current page")
        return entry

    # ── 动作 ──────────────────────────────────────
    @staticmethod
    def _join_url(base_url: str, url: str) -> str:
        """URL 拼接（归一化）：base_url 尾斜杠删除，避免 //path 双斜杠。
        - url 以 / 开头：拼 base_url 域名根
        - url 无协议无前导斜杠：拼 base_url 目录
        - 完整 URL（http/https/file）：原样返回
        """
        if url.startswith("/"):
            return base_url.rstrip("/") + url
        if url.startswith(("http://", "https://", "file://")):
            return url
        return base_url.rstrip("/") + "/" + url

    def navigate(self, url: str) -> None:
        """导航到 URL。相对路径拼 base_url（见 _join_url 归一化规则）。"""
        self.page.goto(self._join_url(self.base_url, url), wait_until="load", timeout=15000)

    def click(self, element_id: int) -> None:
        """点击元素中心（真实鼠标点击）。

        与 dblclick/right_click 一致：SVG 元素（如 <text>）没有 el.click() 方法，
        JS 调用会崩溃；真实坐标点击对任何可见元素都有效，也更接近真实用户交互。
        """
        frame, local_id = self._frame_for(element_id)
        box = frame.evaluate("""(id) => {
            const els = window.__agentCollect('__SEL__');
            const el = els[id];
            if (!el) throw new Error('element ' + id + ' not found in current page');
            const r = el.getBoundingClientRect();
            if (!r.width && !r.height) throw new Error('element ' + id + ' is not visible (0x0)');
            return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
        }""".replace("__SEL__", _SEL), local_id)
        self.page.mouse.click(box["x"], box["y"])
        self._settle()

    def input(self, element_id: int, text: str) -> None:
        """聚焦元素后用真实键盘输入（对 React 等受控组件可靠）。

        替换语义：先全选（Ctrl+A）再输入——向已有内容的输入框填新值
        （编辑 Todo、改数量、改昵称）时替换原有文本，避免追加拼接。
        """
        frame, local_id = self._frame_for(element_id)
        frame.evaluate("""(id) => {
            const els = window.__agentCollect('__SEL__');
            const el = els[id];
            if (!el) throw new Error('element ' + id + ' not found in current page');
            el.focus();
            // 不可聚焦元素（label 等）focus 会静默失败，键盘输入会落到别处——必须抛错
            if (document.activeElement !== el) {
                throw new Error('element ' + id + ' is not focusable (input 需要 input/textarea)');
            }
        }""".replace("__SEL__", _SEL), local_id)
        self.page.keyboard.press("Control+a")
        self.page.keyboard.insert_text(text)

    def press(self, key: str, element_id=None) -> None:
        """按键盘按键：支持空格分隔的按键序列（"ArrowRight ArrowRight ArrowRight"）
        与和弦（"Control+a"）。element_id 非空时先聚焦该元素（如方向键调整 range）。

        keydown/keyup 为真实事件，触发框架监听。
        """
        if element_id is not None:
            frame, local_id = self._frame_for(element_id)
            frame.evaluate("""(id) => {
                const els = window.__agentCollect('__SEL__');
                const el = els[id];
                if (!el) throw new Error('element ' + id + ' not found in current page');
                el.focus();
                if (document.activeElement !== el) {
                    throw new Error('element ' + id + ' is not focusable');
                }
            }""".replace("__SEL__", _SEL), local_id)
        for k in key.split(" "):
            if k:
                self.page.keyboard.press(k)

    def hover(self, element_id: int) -> None:
        """悬停元素：真实鼠标移动到元素中心（触发 CSS :hover，显示悬停才出现的控件）。

        不可见元素（0×0）无法悬停 → 抛错，让 Agent 重新观察换可见目标。
        """
        frame, local_id = self._frame_for(element_id)
        box = frame.evaluate("""(id) => {
            const els = window.__agentCollect('__SEL__');
            const el = els[id];
            if (!el) throw new Error('element ' + id + ' not found in current page');
            const r = el.getBoundingClientRect();
            if (!r.width && !r.height) throw new Error('element ' + id + ' is not visible (0x0)');
            return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
        }""".replace("__SEL__", _SEL), local_id)
        self.page.mouse.move(box["x"], box["y"])

    def dblclick(self, element_id: int) -> None:
        """双击元素（真实鼠标双击，触发 dblclick 事件：进入编辑模式等）。"""
        frame, local_id = self._frame_for(element_id)
        box = frame.evaluate("""(id) => {
            const els = window.__agentCollect('__SEL__');
            const el = els[id];
            if (!el) throw new Error('element ' + id + ' not found in current page');
            const r = el.getBoundingClientRect();
            if (!r.width && !r.height) throw new Error('element ' + id + ' is not visible (0x0)');
            return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
        }""".replace("__SEL__", _SEL), local_id)
        self.page.mouse.dblclick(box["x"], box["y"])

    def upload(self, element_id: int, content: str = "") -> None:
        """文件上传：以 buffer 方式 set_input_files 到 <input type=file>
        （真实文件选择，触发 change 事件；无临时文件，无删除时序问题）。"""
        frame, local_id = self._frame_for(element_id)
        frame.evaluate("""(id) => {
            const els = window.__agentCollect('__SEL__');
            const el = els[id];
            if (!el) throw new Error('element ' + id + ' not found in current page');
            if ((el.type || '').toLowerCase() !== 'file') {
                throw new Error('element ' + id + ' is not a file input (type=file)');
            }
            document.querySelectorAll('[data-agent-upload]').forEach(
                (e) => e.removeAttribute('data-agent-upload'));
            el.setAttribute('data-agent-upload', 'true');
        }""".replace("__SEL__", _SEL), local_id)
        frame.locator('input[data-agent-upload="true"]').set_input_files(
            files=[{
                "name": "agent_upload.txt",
                "mimeType": "text/plain",
                "buffer": (content or "test file content").encode("utf-8"),
            }]
        )

    def select_option(self, element_id: int, value: str) -> None:
        """选中原生 <select> 的选项（value 或可见文本，原生控件确定性操作）。

        自定义下拉（combobox/listbox）不走这里——那是普通 click 流程。
        """
        frame, local_id = self._frame_for(element_id)
        frame.evaluate("""(args) => {
            const els = window.__agentCollect('__SEL__');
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
        }""".replace("__SEL__", _SEL), {"id": local_id, "value": value})

    def right_click(self, element_id: int) -> None:
        """右键点击：真实右键（触发 contextmenu 事件，右键菜单/自定义右键热区）。"""
        frame, local_id = self._frame_for(element_id)
        box = frame.evaluate("""(id) => {
            const els = window.__agentCollect('__SEL__');
            const el = els[id];
            if (!el) throw new Error('element ' + id + ' not found in current page');
            const r = el.getBoundingClientRect();
            if (!r.width && !r.height) throw new Error('element ' + id + ' is not visible (0x0)');
            return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
        }""".replace("__SEL__", _SEL), local_id)
        self.page.mouse.click(box["x"], box["y"], button="right")
        self._settle()

    def drag(self, source_id: int, target_id: int) -> None:
        """拖拽：真实鼠标序列（mousedown → 分步 move → mouseup），
        触发浏览器原生 drag 事件与 jQuery UI 类鼠标拖拽。"""
        def center(element_id):
            frame, local_id = self._frame_for(element_id)
            return frame.evaluate("""(id) => {
                const els = window.__agentCollect('__SEL__');
                const el = els[id];
                if (!el) throw new Error('element ' + id + ' not found in current page');
                const r = el.getBoundingClientRect();
                if (!r.width && !r.height) throw new Error('element ' + id + ' is not visible (0x0)');
                return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
            }""".replace("__SEL__", _SEL), local_id)
        src = center(source_id)
        tgt = center(target_id)
        self.page.mouse.move(src["x"], src["y"])
        self.page.mouse.down()
        steps = 12
        for i in range(1, steps + 1):
            self.page.mouse.move(
                src["x"] + (tgt["x"] - src["x"]) * i / steps,
                src["y"] + (tgt["y"] - src["y"]) * i / steps,
            )
        self.page.mouse.up()
        self._settle()

    def scroll(self, direction: str = "down") -> None:
        """滚动：down/up（垂直 600px）或 left/right（水平 600px，宽表格/横排内容）。"""
        amount = 600
        if direction == "up":
            self.page.evaluate("() => window.scrollBy(0, -600)")
        elif direction == "left":
            self.page.evaluate("() => window.scrollBy(-600, 0)")
        elif direction == "right":
            self.page.evaluate("() => window.scrollBy(600, 0)")
        else:
            self.page.evaluate("() => window.scrollBy(0, 600)")
        # 滚动触发的动态加载有延迟（实测 300ms~1s 波动）：轮询等待
        # scrollHeight 变化（加载发生即返回），超时快速跳过——
        # 否则 observe 会拿到加载前的快照（delta=0 假象）
        prev_height = self.page.evaluate("() => document.documentElement.scrollHeight")
        try:
            self.page.wait_for_function(
                "(prev) => document.documentElement.scrollHeight > prev",
                arg=prev_height,
                timeout=1500,
            )
        except Exception:
            pass

    def wait(self, ms: int = 500) -> None:
        """等待页面/元素稳定（如异步渲染）。"""
        self.page.wait_for_timeout(ms)

    def screenshot(self, path: str) -> str:
        self.page.screenshot(path=path)
        return path

    def screenshot_base64(self) -> str:
        """当前页面截图为 base64 PNG（供视觉裁决层）。"""
        import base64
        return base64.b64encode(self.page.screenshot(type="png")).decode()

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
                timeout=1500,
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
