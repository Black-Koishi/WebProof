"""离线 Demo 规则与故障注入；生产运行不得导入本 Module。"""
from backend.domain.contracts import Action
from backend.domain.state import DecideFn
from backend.reasoning.model_calls import StructuredOutputError


def _find(snapshot, text_part: str, tags=None):
    """在 Demo 页面快照中按文本和标签查找元素。

    Args:
        snapshot: 当前页面的结构化观察快照。
        text_part: 用于元素文本和占位符的匹配片段。
        tags: 允许参与匹配的页面标签集合。

    Returns:
        匹配元素的编号；未找到时返回 ``None``。
    """
    for element in snapshot.elements:
        if tags and element.tag not in tags:
            continue
        haystack = f"{element.text} {element.placeholder}".lower()
        if text_part.lower() in haystack:
            return element.index
    return None


def make_login_rule() -> DecideFn:
    """创建登录 Demo 的离线状态机。

    Returns:
        依次填写邮箱、密码并点击登录按钮的规则决策函数。
    """
    phase = {"n": 0}

    def decide(snapshot, goal, state):
        """根据登录 Demo 当前阶段生成下一步动作。

        Args:
            snapshot: 当前页面的结构化观察快照。
            goal: 测试执行目标；规则状态机不读取其内容。
            state: 当前 Agent 状态；规则状态机不读取其内容。

        Returns:
            下一步 Demo 动作；当前页面没有匹配元素时返回 ``None``。
        """
        del goal, state
        if phase["n"] == 0:
            index = _find(snapshot, "email", ("input",)) or _find(
                snapshot, "Enter your email", ("input",),
            )
            if index is None:
                return None
            phase["n"] = 1
            return Action(
                action="input", element_id=index, text="test@test.com", reason="[规则]输入邮箱",
            )
        if phase["n"] == 1:
            index = _find(snapshot, "password", ("input",)) or _find(
                snapshot, "Enter your password", ("input",),
            )
            if index is None:
                return None
            phase["n"] = 2
            return Action(
                action="input", element_id=index, text="secret123", reason="[规则]输入密码",
            )
        if phase["n"] == 2:
            index = _find(snapshot, "Sign in", ("button",))
            if index is None:
                return None
            phase["n"] = 3
            return Action(action="click", element_id=index, reason="[规则]点击登录")
        if "dashboard" in snapshot.url:
            return Action(
                action="finish",
                verdict="PASS",
                reason="[规则]已进入 dashboard",
                evidence_refs=[{
                    "observation_id": snapshot.observation_id,
                    "source_type": "url",
                    "claim": "URL 已进入 dashboard",
                }],
            )
        return None

    return decide


def make_cart_rule() -> DecideFn:
    """创建购物车 Demo 的离线状态机。

    Returns:
        依次加购、结算并下单的规则决策函数。
    """
    phase = {"n": 0}

    def decide(snapshot, goal, state):
        """根据购物车 Demo 当前阶段生成下一步动作。

        Args:
            snapshot: 当前页面的结构化观察快照。
            goal: 测试执行目标；规则状态机不读取其内容。
            state: 当前 Agent 状态；规则状态机不读取其内容。

        Returns:
            下一步 Demo 动作；当前页面没有匹配元素时返回 ``None``。
        """
        del goal, state
        if phase["n"] == 0:
            index = _find(snapshot, "Add to cart", ("button",))
            if index is None:
                return None
            phase["n"] = 1
            return Action(action="click", element_id=index, reason="[规则]加第一个商品到购物车")
        if phase["n"] == 1:
            index = _find(snapshot, "Checkout", ("button", "a"))
            if index is None:
                return None
            phase["n"] = 2
            return Action(action="click", element_id=index, reason="[规则]进入结算")
        if phase["n"] == 2:
            index = _find(snapshot, "Place order", ("button",))
            if index is None:
                return None
            phase["n"] = 3
            return Action(action="click", element_id=index, reason="[规则]提交订单")
        if "success" in snapshot.url:
            return Action(
                action="finish",
                verdict="PASS",
                reason="[规则]下单成功",
                evidence_refs=[{
                    "observation_id": snapshot.observation_id,
                    "source_type": "url",
                    "claim": "URL 已进入订单成功页",
                }],
            )
        return None

    return decide


def make_dev_decide(
    use_llm: bool = True,
    fault_inject: bool = False,
    rule=None,
    browser_adapter=None,
) -> DecideFn:
    """装配仅供本地验证使用的模型优先、Demo 规则回退决策函数。

    Args:
        use_llm: 是否优先调用真实 Agent 模型。
        fault_inject: 是否在第一轮故意生成无效元素点击。
        rule: 模型无有效动作时使用的 Demo 规则；默认使用登录规则。
        browser_adapter: 提供截图的浏览器适配器。

    Returns:
        带 Demo 规则回退和可选故障注入的开发决策函数。
    """
    rule = rule or make_login_rule()
    faulted = {"done": False}
    hybrid = None
    if use_llm:
        from backend.reasoning.decision import (
            DOMDecisionAdapter,
            HybridDecisionAdapter,
            VisualDecisionAdapter,
        )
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
            visual_budget=5,
        )

    def decide(snapshot, goal, state):
        """执行开发故障注入、模型决策和 Demo 规则回退。

        Args:
            snapshot: 当前页面的结构化观察快照。
            goal: 测试执行需要完成的目标。
            state: 当前测试执行的 Agent 状态。

        Returns:
            下一步模型或 Demo 规则动作；无法生成动作时返回 ``None``。
        """
        if fault_inject and not faulted["done"]:
            faulted["done"] = True
            return Action(action="click", element_id=999, reason="[故障注入]故意选不存在的元素")
        if use_llm:
            try:
                action = hybrid.decide(snapshot, goal, state)
            except StructuredOutputError:
                return None
            except Exception:
                action = None
            if action is not None:
                return action
        return rule(snapshot, goal, state)

    return decide
