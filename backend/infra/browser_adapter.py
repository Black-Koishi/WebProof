"""BrowserAdapter：我们定义的浏览器接口（观察 + 动作 + 断言）。

契约约束：PageSnapshot 的 index 是瞬态引用，observe→决策→执行→重观察
必须原子化，索引绝不跨观察复用。
"""
import os

from playwright.sync_api import sync_playwright

from backend.infra.adapter_js import _ENUM_JS, _INIT_JS, _SEL
from backend.domain.contracts import PageSnapshot


class StaleElementReferenceError(RuntimeError):
    """动作引用的元素已不再属于当前观察。"""


class ElementOutsideViewportError(RuntimeError):
    """元素当前没有任何可点击区域落在主页面视口内。"""


class BrowserAdapter:
    """对浏览器的统一封装：observe / 动作 / 确定性断言。"""

    def __init__(self, headless: bool = True, base_url: str = "http://localhost:8000"):
        """初始化 Playwright：注入枚举脚本、挂弹窗/新标签处理。

        Args:
            headless: 是否使用无界面浏览器运行。
            base_url: 项目对应的网站基础地址。
        """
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
        """弹窗处理器：按策略接受/取消，记录到 pending_dialogs。

        Args:
            dialog: 浏览器弹窗对象。

        Returns:
            无返回值。
        """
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
        """为下一次弹窗设置响应策略（accept/dismiss），一次性生效。

        Args:
            policy: 浏览器弹窗的处理策略。

        Returns:
            无返回值。
        """
        self._dialog_policy = policy

    def _on_new_page(self, page) -> None:
        """新标签页创建 → 自动跟随（Agent 不再对着旧页空转）。

        Args:
            page: 从 1 开始的页码。

        Returns:
            无返回值。
        """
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

        Returns:
            最新的结构化页面快照。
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
            cap = 1500 if fi == 0 else 300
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
                canvas_count: document.querySelectorAll('canvas').length,
                svg_count: document.querySelectorAll('svg').length,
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
            body_text="\n".join(body_parts)[:1500],
            dialogs=dialogs,
            tabs={"total": len(pages), "current_index": current_index},
            page_info=page_info,
            viewport=self.page.evaluate("() => ({width: window.innerWidth, height: window.innerHeight, device_scale_factor: window.devicePixelRatio || 1})"),
        )

    def _frame_for(self, element_id: int):
        """按全局 index 找 (frame, frame 内局部 index)；瞬态映射，仅本次快照有效。

        Args:
            element_id: 页面快照中的元素编号。

        Returns:
            元素所属 Frame 与其在该 Frame 中的局部编号。
        """
        entry = self._element_frames.get(element_id)
        if entry is None:
            raise KeyError(f"element {element_id} not found in current page")
        return entry

    def _element_handle_for(self, element_id: int):
        """返回本次观察冻结的元素对象，拒绝重新枚举后的同序号元素。"""
        frame, local_id = self._frame_for(element_id)
        handle = frame.evaluate_handle("""(id) => {
            const els = window.__agentCurrentElements;
            if (!Array.isArray(els)) {
                throw new Error('current observation elements are unavailable');
            }
            const el = els[id];
            if (!el || !el.isConnected) {
                throw new Error('element ' + id + ' is stale or detached');
            }
            return el;
        }""", local_id)
        element = handle.as_element()
        if element is None:
            handle.dispose()
            raise StaleElementReferenceError(
                f"element {element_id} no longer resolves to a DOM element"
            )
        return element

    def _action_point(self, element_id: int) -> dict[str, float]:
        """计算元素在主页面视口内的安全操作点。

        ElementHandle.bounding_box() 返回相对主 frame 视口的坐标，因此这里
        同时覆盖 iframe 坐标换算。完全位于视口外的元素会被拒绝；部分可见
        元素只取可见交集的中心，避免鼠标落到视口边界外。
        """
        element = self._element_handle_for(element_id)
        try:
            box = element.bounding_box()
            if box is None or box["width"] <= 0 or box["height"] <= 0:
                raise StaleElementReferenceError(
                    f"element {element_id} is hidden, detached, or has no layout box"
                )

            viewport = self.page.evaluate(
                "() => ({width: window.innerWidth, height: window.innerHeight})"
            )
            left = max(0.0, float(box["x"]))
            top = max(0.0, float(box["y"]))
            right = min(float(viewport["width"]), float(box["x"] + box["width"]))
            bottom = min(float(viewport["height"]), float(box["y"] + box["height"]))
            if right <= left or bottom <= top:
                raise ElementOutsideViewportError(
                    f"element {element_id} 位于当前视口外，请先滚动并重新观察"
                )
            return {"x": (left + right) / 2, "y": (top + bottom) / 2}
        finally:
            element.dispose()

    def _require_element_in_viewport(self, element_id: int) -> None:
        """为键盘/表单类元素动作复用同一视口硬校验。"""
        self._action_point(element_id)

    # ── 动作 ──────────────────────────────────────
    @staticmethod
    def _join_url(base_url: str, url: str) -> str:
        """URL 拼接（归一化）：base_url 尾斜杠删除，避免 //path 双斜杠。
        - url 以 / 开头：拼 base_url 域名根
        - url 无协议无前导斜杠：拼 base_url 目录
        - 完整 URL（http/https/file）：原样返回

        Args:
            base_url: 项目对应的网站基础地址。
            url: 要访问或记录的页面地址。

        Returns:
            处理得到的文本。
        """
        if url.startswith("/"):
            return base_url.rstrip("/") + url
        if url.startswith(("http://", "https://", "file://")):
            return url
        return base_url.rstrip("/") + "/" + url

    def navigate(self, url: str) -> None:
        """导航到 URL。相对路径拼 base_url（见 _join_url 归一化规则）。

        Args:
            url: 要访问或记录的页面地址。

        Returns:
            无返回值。
        """
        timeout_ms = int(os.getenv("WEBPROOF_NAVIGATION_TIMEOUT_MS", "60000"))
        if timeout_ms <= 0:
            raise ValueError("WEBPROOF_NAVIGATION_TIMEOUT_MS 必须为正整数")
        self.page.goto(self._join_url(self.base_url, url), wait_until="load", timeout=timeout_ms)

    def click(self, element_id: int) -> None:
        """点击元素中心（真实鼠标点击）。

        与 dblclick/right_click 一致：SVG 元素（如 <text>）没有 el.click() 方法，
        JS 调用会崩溃；真实坐标点击对任何可见元素都有效，也更接近真实用户交互。

        Args:
            element_id: 页面快照中的元素编号。

        Returns:
            无返回值。
        """
        point = self._action_point(element_id)
        self.page.mouse.click(point["x"], point["y"])
        self._settle()

    def click_at(self, x: float, y: float) -> None:
        """在当前观察的视口内，按归一化坐标执行点击。

        Args:
            x: 视口内归一化横坐标。
            y: 视口内归一化纵坐标。

        Returns:
            无返回值。
        """
        viewport = self.page.evaluate("() => ({width: window.innerWidth, height: window.innerHeight})")
        self.page.mouse.click(x * viewport["width"], y * viewport["height"])
        self._settle()

    def input(self, element_id: int, text: str) -> None:
        """聚焦元素后用真实键盘输入（对 React 等受控组件可靠）。

        替换语义：先全选（Ctrl+A）再输入——向已有内容的输入框填新值
        （编辑 Todo、改数量、改昵称）时替换原有文本，避免追加拼接。

        Args:
            element_id: 页面快照中的元素编号。
            text: 要输入、匹配或解析的文本。

        Returns:
            无返回值。
        """
        self._require_element_in_viewport(element_id)
        frame, local_id = self._frame_for(element_id)
        frame.evaluate("""(id) => {
            const els = window.__agentCurrentElements;
            const el = els[id];
            if (!el || !el.isConnected) throw new Error('element ' + id + ' is stale or detached');
            el.focus();
            // 不可聚焦元素（label 等）focus 会静默失败，键盘输入会落到别处——必须抛错
            if (document.activeElement !== el) {
                throw new Error('element ' + id + ' is not focusable (input 需要 input/textarea)');
            }
        }""", local_id)
        self.page.keyboard.press("Control+a")
        self.page.keyboard.insert_text(text)

    def press(self, key: str, element_id=None) -> None:
        """按键盘按键：支持空格分隔的按键序列（"ArrowRight ArrowRight ArrowRight"）
        与和弦（"Control+a"）。element_id 非空时先聚焦该元素（如方向键调整 range）。

        keydown/keyup 为真实事件，触发框架监听。

        Args:
            key: 需要读取或更新的字段键。
            element_id: 页面快照中的元素编号。

        Returns:
            无返回值。
        """
        if element_id is not None:
            self._require_element_in_viewport(element_id)
            frame, local_id = self._frame_for(element_id)
            frame.evaluate("""(id) => {
                const els = window.__agentCurrentElements;
                const el = els[id];
                if (!el || !el.isConnected) throw new Error('element ' + id + ' is stale or detached');
                el.focus();
                if (document.activeElement !== el) {
                    throw new Error('element ' + id + ' is not focusable');
                }
            }""", local_id)
        for k in key.split(" "):
            if k:
                self.page.keyboard.press(k)

    def hover(self, element_id: int) -> None:
        """悬停元素：真实鼠标移动到元素中心（触发 CSS :hover，显示悬停才出现的控件）。

        不可见元素（0×0）无法悬停 → 抛错，让 Agent 重新观察换可见目标。

        Args:
            element_id: 页面快照中的元素编号。

        Returns:
            无返回值。
        """
        point = self._action_point(element_id)
        self.page.mouse.move(point["x"], point["y"])

    def dblclick(self, element_id: int) -> None:
        """双击元素（真实鼠标双击，触发 dblclick 事件：进入编辑模式等）。

        Args:
            element_id: 页面快照中的元素编号。

        Returns:
            无返回值。
        """
        point = self._action_point(element_id)
        self.page.mouse.dblclick(point["x"], point["y"])

    def upload(self, element_id: int, content: str = "") -> None:
        """文件上传：以 buffer 方式 set_input_files 到 <input type=file>
        （真实文件选择，触发 change 事件；无临时文件，无删除时序问题）。

        Args:
            element_id: 页面快照中的元素编号。
            content: 需要解析或发送的原始内容。

        Returns:
            无返回值。
        """
        self._require_element_in_viewport(element_id)
        frame, local_id = self._frame_for(element_id)
        frame.evaluate("""(id) => {
            const els = window.__agentCurrentElements;
            const el = els[id];
            if (!el || !el.isConnected) throw new Error('element ' + id + ' is stale or detached');
            if ((el.type || '').toLowerCase() !== 'file') {
                throw new Error('element ' + id + ' is not a file input (type=file)');
            }
            document.querySelectorAll('[data-agent-upload]').forEach(
                (e) => e.removeAttribute('data-agent-upload'));
            el.setAttribute('data-agent-upload', 'true');
        }""", local_id)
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

        Args:
            element_id: 页面快照中的元素编号。
            value: 需要校验、转换或保存的值。

        Returns:
            无返回值。
        """
        self._require_element_in_viewport(element_id)
        frame, local_id = self._frame_for(element_id)
        frame.evaluate("""(args) => {
            const els = window.__agentCurrentElements;
            const el = els[args.id];
            if (!el || !el.isConnected) throw new Error('element ' + args.id + ' is stale or detached');
            if (el.tagName.toLowerCase() !== 'select') {
                throw new Error('element ' + args.id + ' is not a <select>');
            }
            const matched = [...el.options].find(o => o.value === args.value || o.text === args.value);
            if (!matched) {
                throw new Error('option "' + args.value + '" not found in select options');
            }
            el.value = matched.value;
            el.dispatchEvent(new Event('change', { bubbles: true }));
        }""", {"id": local_id, "value": value})

    def right_click(self, element_id: int) -> None:
        """右键点击：真实右键（触发 contextmenu 事件，右键菜单/自定义右键热区）。

        Args:
            element_id: 页面快照中的元素编号。

        Returns:
            无返回值。
        """
        point = self._action_point(element_id)
        self.page.mouse.click(point["x"], point["y"], button="right")
        self._settle()

    def drag(self, source_id: int, target_id: int) -> None:
        """拖拽：真实鼠标序列（mousedown → 分步 move → mouseup），
        触发浏览器原生 drag 事件与 jQuery UI 类鼠标拖拽。

        Args:
            source_id: 拖拽起点元素编号。
            target_id: 拖拽终点元素编号。

        Returns:
            无返回值。
        """
        src = self._action_point(source_id)
        tgt = self._action_point(target_id)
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

    def drag_path(self, points: list[dict]) -> None:
        """按某次观察生成的有界归一化路径执行拖拽。

        Args:
            points: 拖拽路径中的归一化坐标点。

        Returns:
            无返回值。
        """
        viewport = self.page.evaluate("() => ({width: window.innerWidth, height: window.innerHeight})")
        pixels = [
            (point["x"] * viewport["width"], point["y"] * viewport["height"])
            for point in points
        ]
        self.page.mouse.move(*pixels[0])
        self.page.mouse.down()
        for x, y in pixels[1:]:
            self.page.mouse.move(x, y, steps=2)
        self.page.mouse.up()
        self._settle()

    def scroll(self, direction: str = "down") -> None:
        """滚动：down/up（垂直 600px）或 left/right（水平 600px，宽表格/横排内容）。

        Args:
            direction: 页面滚动方向。

        Returns:
            无返回值。
        """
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
        """等待页面/元素稳定（如异步渲染）。

        Args:
            ms: 等待时间，单位为毫秒。

        Returns:
            无返回值。
        """
        self.page.wait_for_timeout(ms)

    def screenshot(self, path: str) -> str:
        """截图保存到指定路径并返回路径。

        Args:
            path: 数据库、截图或配置文件路径。

        Returns:
            处理得到的文本。
        """
        self.page.screenshot(path=path)
        return path

    def screenshot_base64(self) -> str:
        """当前页面截图为 base64 PNG（供视觉裁决层）。

        Returns:
            处理得到的文本。
        """
        import base64
        return base64.b64encode(self.page.screenshot(type="png")).decode()

    def annotated_screenshot_base64(self) -> str:
        """为视觉规划器生成带有当前元素编号的 Base64 截图。

        Returns:
            处理得到的文本。
        """
        import base64
        self.page.evaluate("""() => {
            document.querySelectorAll('[data-agent-overlay]').forEach(x => x.remove());
            const root = document.createElement('div');
            root.dataset.agentOverlay = 'root';
            root.style.cssText = 'position:fixed;inset:0;z-index:2147483647;pointer-events:none';
            const els = Array.isArray(window.__agentCurrentElements)
              ? window.__agentCurrentElements : [];
            els.forEach((el, index) => {
                const r = el.getBoundingClientRect();
                if ((!r.width && !r.height) || r.right <= 0 || r.bottom <= 0 ||
                    r.left >= window.innerWidth || r.top >= window.innerHeight) return;
                const box = document.createElement('div');
                box.dataset.agentOverlay = 'box';
                box.style.cssText = `position:absolute;left:${r.x}px;top:${r.y}px;width:${r.width}px;height:${r.height}px;border:2px solid #ff3b30;box-sizing:border-box`;
                const badge = document.createElement('span');
                badge.textContent = String(index);
                badge.style.cssText = 'position:absolute;left:-2px;top:-18px;background:#ff3b30;color:white;font:12px/16px sans-serif;padding:0 4px';
                box.appendChild(badge);
                root.appendChild(box);
            });
            document.documentElement.appendChild(root);
        }""")
        try:
            return base64.b64encode(self.page.screenshot(type="png")).decode()
        finally:
            self.page.evaluate("() => document.querySelectorAll('[data-agent-overlay]').forEach(x => x.remove())")

    def get_url(self) -> str:
        """返回当前页面 URL。

        Returns:
            处理得到的文本。
        """
        return self.page.url

    def get_benchmark_oracle(self) -> dict:
        """当环境提供 MiniWoB 完成信号时，读取该基准自带的裁决结果。

        Returns:
            处理得到的结构化数据。
        """
        try:
            value = self.page.evaluate("""() => {
                const hasDone = typeof window.WOB_DONE_GLOBAL !== 'undefined';
                const hasReward = typeof window.WOB_RAW_REWARD_GLOBAL !== 'undefined';
                if (!hasDone && !hasReward) return {available: false};
                return {
                    available: true,
                    done: hasDone ? Boolean(window.WOB_DONE_GLOBAL) : null,
                    reward: hasReward ? Number(window.WOB_RAW_REWARD_GLOBAL) : null,
                };
            }""")
            return value if isinstance(value, dict) else {"available": False}
        except Exception:
            return {"available": False}

    def _settle(self) -> None:
        """动作后等待页面稳定：若触发了导航（URL 变化）则等新页面 load，超时快速跳过。

        不能只调 wait_for_load_state：动作是 evaluate 里的 DOM click，导航尚未开始时
        页面已处于 load 态，该调用会立即返回而等不到新页面（见 d1 诊断）。

        Returns:
            无返回值。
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
        """断言：URL 包含指定片段。

        Args:
            part: 当前处理的模型响应片段。

        Returns:
            条件成立时返回 `True`，否则返回 `False`。
        """
        return part in self.page.url

    def assert_text_visible(self, text: str) -> bool:
        """断言：指定文本可见（5s 超时）。

        Args:
            text: 要输入、匹配或解析的文本。

        Returns:
            条件成立时返回 `True`，否则返回 `False`。
        """
        try:
            self.page.get_by_text(text, exact=False).first.wait_for(state="visible", timeout=5000)
            return True
        except Exception:
            return False

    def assert_element_visible(self, selector: str, name: str | None = None) -> bool:
        """断言元素可见。

        新配置使用 CSS selector；保留 role/name 双参数兼容旧调用。

        Args:
            selector: 用于定位页面元素的 CSS 选择器。
            name: 领域对象的显示名称。

        Returns:
            条件成立时返回 `True`，否则返回 `False`。
        """
        try:
            locator = (
                self.page.get_by_role(selector, name=name)
                if name is not None
                else self.page.locator(selector)
            )
            locator.first.wait_for(state="visible", timeout=5000)
            return True
        except Exception:
            return False

    def close(self) -> None:
        """关闭浏览器并停止 Playwright。

        Returns:
            无返回值。
        """
        try:
            self._browser.close()
        finally:
            self._pw.stop()
