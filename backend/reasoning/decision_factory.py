"""生产 Agent 决策函数装配。"""
from backend.domain.state import DecideFn
from backend.reasoning.decision import (
    DOMDecisionAdapter,
    HybridDecisionAdapter,
    VisualDecisionAdapter,
)
from backend.reasoning.model_calls import StructuredOutputError


def make_decide(browser_adapter=None) -> DecideFn:
    """装配只依赖模型能力的生产决策函数。

    结构化输出修复后仍不合法时返回 ``None``，让运行时重新观察页面；其他
    模型错误原样向上抛出，不回退任何针对具体测试流程的规则。

    Args:
        browser_adapter: 提供页面操作和截图的浏览器适配器；未配置视觉模型时
            可以为空。

    Returns:
        已装配 DOM 决策和可选视觉决策的生产决策函数。
    """
    from backend.reasoning.llm import decide as llm_decide
    from backend.reasoning.llm import decide_visual, vision_enabled

    visual = (
        VisualDecisionAdapter(decide_visual, browser_adapter)
        if browser_adapter is not None and vision_enabled()
        else None
    )
    hybrid = HybridDecisionAdapter(
        dom=DOMDecisionAdapter(llm_decide),
        visual=visual,
        visual_budget=5,  # 第六次视觉调用留给独立最终裁决。
    )

    def decide(snapshot, goal, state):
        """根据当前观察生成下一步动作，不执行 Demo 规则回退。

        Args:
            snapshot: 当前页面的结构化观察快照。
            goal: 测试执行需要完成的目标。
            state: 当前测试执行的 Agent 状态。

        Returns:
            下一步 Agent 动作；结构化输出无法修复时返回 ``None``。

        Raises:
            Exception: DOM 或视觉模型发生不可恢复错误。
        """
        try:
            action = hybrid.decide(snapshot, goal, state)
        except StructuredOutputError:
            # 本轮不执行动作，回到 Observe 获取新快照；持续异常最终由护栏收敛。
            return None
        if action is None:
            raise RuntimeError("模型未能返回有效决策")
        return action

    return decide
