"""决策函数工厂：LLM 优先 + 规则 stub 回退（规则/LLM 两路径共用）。

- make_decide(use_llm, fault_inject)：返回符合 runtime.DecideFn 签名的
  (snapshot, goal, state) -> Action | None 决策函数
- LLM 决策失败（网络/解析/校验）时回退规则 stub，保证闭环不依赖 LLM
- fault_inject：把第一次决策替换为「点击不存在的元素」，用于验证失败恢复
"""
from backend.domain.contracts import Action
from backend.domain.state import DecideFn


def make_login_rule():
    """规则 stub（登录专用）：email → password → signin → finish 阶段状态机。

    基于快照找元素（text/placeholder 匹配）；若页面已跳走（LLM 已代为完成某步），
    按 URL 判断直接 finish，保证回退路径也能跑通闭环。
    """
    phase = {"n": 0}

    def find(snap, text_part, tags=None):
        """按文本/占位符匹配目标元素；tags 限定标签类型（避免匹配到 label 等
        不可聚焦/不可点击的元素）。"""
        for el in snap.elements:
            if tags and el.tag not in tags:
                continue
            haystack = f"{el.text} {el.placeholder}".lower()
            if text_part.lower() in haystack:
                return el.index
        return None

    def decide(snap, goal, state):
        """登录流程状态机：email → password → signin → finish。"""
        n = phase["n"]
        if n == 0:
            idx = find(snap, "email", ("input",)) or find(snap, "Enter your email", ("input",))
            if idx is None:
                return None
            phase["n"] = 1
            return Action(action="input", element_id=idx, text="test@test.com", reason="[规则]输入邮箱")
        if n == 1:
            idx = find(snap, "password", ("input",)) or find(snap, "Enter your password", ("input",))
            if idx is None:
                return None
            phase["n"] = 2
            return Action(action="input", element_id=idx, text="secret123", reason="[规则]输入密码")
        if n == 2:
            idx = find(snap, "Sign in", ("button",))
            if idx is None:
                return None
            phase["n"] = 3
            return Action(action="click", element_id=idx, reason="[规则]点击登录")
        if "dashboard" in snap.url:
            return Action(
                action="finish", verdict="PASS", reason="[规则]已进入 dashboard",
                evidence_refs=[
                    {"observation_id": snap.observation_id, "source_type": "url",
                     "claim": "URL 已进入 dashboard"},
                ],
            )
        return None

    return decide


def make_cart_rule():
    """规则 stub（购物车 stretch）：Add to cart → Checkout → Place order → finish。"""
    phase = {"n": 0}

    def find(snap, text_part, tags=None):
        """按文本/占位符匹配目标元素。"""
        for el in snap.elements:
            if tags and el.tag not in tags:
                continue
            haystack = f"{el.text} {el.placeholder}".lower()
            if text_part.lower() in haystack:
                return el.index
        return None

    def decide(snap, goal, state):
        """购物车流程状态机：加购 → 结算 → 下单 → finish。"""
        n = phase["n"]
        if n == 0:
            idx = find(snap, "Add to cart", ("button",))
            if idx is None:
                return None
            phase["n"] = 1
            return Action(action="click", element_id=idx, reason="[规则]加第一个商品到购物车")
        if n == 1:
            idx = find(snap, "Checkout", ("button", "a"))
            if idx is None:
                return None
            phase["n"] = 2
            return Action(action="click", element_id=idx, reason="[规则]进入结算")
        if n == 2:
            idx = find(snap, "Place order", ("button",))
            if idx is None:
                return None
            phase["n"] = 3
            return Action(action="click", element_id=idx, reason="[规则]提交订单")
        if "success" in snap.url:
            return Action(
                action="finish", verdict="PASS", reason="[规则]下单成功",
                evidence_refs=[
                    {"observation_id": snap.observation_id, "source_type": "url",
                     "claim": "URL 已进入订单成功页"},
                ],
            )
        return None

    return decide


def make_decide(use_llm: bool = True, fault_inject: bool = False, rule=None) -> DecideFn:
    """决策包装：LLM 优先（失败回退规则 stub）。

    use_llm=False：纯规则（不依赖网络）。fault_inject=True：首次决策注入
    「点击不存在的元素 999」，验证 runtime 的「重新观察 + re-plan」恢复。
    rule：规则 stub 决策函数（默认登录规则，可传 make_cart_rule() 等）。
    """
    rule = rule or make_login_rule()
    faulted = {"done": False}

    def decide(snap, goal, state):
        """决策：LLM 优先，失败回退规则 stub（含故障注入）。"""
        # 故障注入：对 LLM/规则路径均生效
        if fault_inject and not faulted["done"]:
            faulted["done"] = True
            return Action(action="click", element_id=999, reason="[故障注入]故意选不存在的元素")
        if use_llm:
            from backend.reasoning.llm import decide as llm_decide
            state.llm_calls += 1
            # 导航检测：上次动作后页面 URL 变化 → 显式提示「导航已发生」
            nav_hint = ""
            if state.action_history and state.page_snapshot:
                last_url = state.action_history[-1].url
                cur_url = state.page_snapshot.url
                if last_url and last_url != cur_url:
                    nav_hint = (
                        f"\n\n⚠️ 上次动作后页面已跳转：{last_url} → {cur_url}"
                        "（导航已发生）。若测试目标是「完成跳转」，此刻即已达成。"
                    )
            act = llm_decide(
                snap, goal,
                history=state.action_history,
                prev_plan_progress=state.plan_progress,
                stall_count=state.stall_count,
                assertions=state.assertions,
                nav_hint=nav_hint,
                initial_summary=state.initial_summary,
            )
            if act is not None:
                return act
        return rule(snap, goal, state)

    return decide
