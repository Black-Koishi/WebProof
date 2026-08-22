"""Choose the cheapest decision capability that can still solve the current page."""
from dataclasses import dataclass
from typing import Literal

from backend.domain.contracts import PageSnapshot


DecisionMode = Literal["dom", "visual"]


@dataclass(frozen=True)
class CapabilityDecision:
    mode: DecisionMode
    reason: str
    spatial: bool = False


class CapabilityRouter:
    """Route ordinary semantic work to DOM and spatial work to vision."""

    SPATIAL_TERMS = (
        "颜色", "形状", "坐标", "画线", "画一条", "拖拽", "拖动",
        "滑块", "方块", "圆形", "三角形",
        "color", "shape", "coordinate", "draw", "drag", "slider",
        "canvas",
    )

    def route(
        self,
        *,
        goal: str,
        snapshot: PageSnapshot,
        stall_count: int,
        consecutive_failures: int,
    ) -> CapabilityDecision:
        """根据目标、页面能力和停滞信号选择 DOM 或视觉决策。

        Args:
            goal: 测试执行需要完成的目标。
            snapshot: 当前页面的结构化观察快照。
            stall_count: 连续未产生有效页面变化的次数。
            consecutive_failures: 连续动作失败次数。

        Returns:
            选定的决策模式及路由原因。
        """
        normalized_goal = goal.casefold()
        if any(term in normalized_goal for term in self.SPATIAL_TERMS):
            return CapabilityDecision("visual", "spatial_goal", spatial=True)
        if consecutive_failures >= 2:
            return CapabilityDecision("visual", "repeated_action_failure")
        if stall_count >= 2:
            return CapabilityDecision("visual", "repeated_stall")
        page_info = snapshot.page_info or {}
        has_graphic_surface = bool(
            page_info.get("canvas_count", 0) or page_info.get("svg_count", 0)
        )
        meaningful_targets = [e for e in snapshot.elements if e.visible and e.enabled]
        if has_graphic_surface and not meaningful_targets:
            return CapabilityDecision("visual", "missing_dom_target", spatial=True)
        return CapabilityDecision("dom", "semantic_dom")
