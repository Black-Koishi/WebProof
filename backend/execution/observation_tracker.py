"""页面观察编号、差分、初始锚点和停滞检测。"""
from __future__ import annotations

import hashlib

from backend.domain.contracts import PageSnapshot
from backend.domain.state import AgentState
from backend.infra.browser_adapter import BrowserAdapter


class ObservationTracker:
    """把浏览器快照转换为运行状态可消费的观察更新。"""

    def __init__(self, browser: BrowserAdapter):
        """绑定当前测试执行独占的浏览器 Adapter。

        Args:
            browser: 当前浏览器实例。
        """
        self.browser = browser

    def capture(self, state: AgentState) -> dict:
        """编号新观察，并计算初始锚点、页面差分与停滞次数。

        Args:
            state: 当前测试执行的 Agent 状态。

        Returns:
            处理得到的结构化数据。
        """
        snapshot = self.browser.observe()
        observation_id = len(state.observations) + 1
        snapshot = snapshot.model_copy(update={
            "observation_id": observation_id,
            "screenshot_ref": f"observation-{observation_id}",
        })

        initial_summary = state.initial_summary
        if not initial_summary:
            elements = "; ".join(
                f"[{element.index}]{element.tag}={element.text[:30]}"
                for element in snapshot.elements[:30] if element.text
            )
            initial_summary = (
                f"URL: {snapshot.url}；标题: {snapshot.title}；"
                f"正文前 200 字: {snapshot.body_text[:200]}；元素: {elements}"
            )

        initial_screenshot = state.initial_screenshot
        if not initial_screenshot:
            try:
                initial_screenshot = self.browser.screenshot_base64()
            except Exception:
                initial_screenshot = ""

        if state.page_snapshot is not None:
            previous_info = state.page_snapshot.page_info or {}
            previous_body = state.page_snapshot.body_text or ""
            delta = {
                "elements_delta": len(snapshot.elements) - len(state.page_snapshot.elements),
                "text_delta": (snapshot.page_info or {}).get("text_len", 0)
                - previous_info.get("text_len", 0),
                "text_changed": (snapshot.body_text or "") != previous_body,
            }
            snapshot = snapshot.model_copy(update={
                "page_info": {**(snapshot.page_info or {}), "delta": delta},
            })

        fingerprint = snapshot_fingerprint(snapshot)
        previous_action = state.action_history[-1].action if state.action_history else None
        if fingerprint == state.last_fingerprint:
            if previous_action == "scroll" and (snapshot.page_info or {}).get("viewports_below", 0) > 0:
                stall_count = 0
            else:
                stall_count = state.stall_count + 1
        else:
            stall_count = 0
        return {
            "page_snapshot": snapshot,
            "observations": [*state.observations, snapshot],
            "last_fingerprint": fingerprint,
            "stall_count": stall_count,
            "initial_summary": initial_summary,
            "initial_screenshot": initial_screenshot,
        }


def snapshot_fingerprint(snapshot: PageSnapshot) -> str:
    """生成忽略瞬态噪声的页面摘要，用于连续停滞检测。

    Args:
        snapshot: 当前页面的结构化观察快照。

    Returns:
        处理得到的文本。
    """
    parts = [snapshot.url]
    for element in snapshot.elements[:200]:
        parts.append(f"{element.tag}:{element.type}:{element.text[:20]}:{element.checked}")
    parts.append(snapshot.body_text[:500])
    parts.append("|".join(
        dialog.get("type", "") + dialog.get("message", "")[:40]
        for dialog in snapshot.dialogs
    ))
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]
