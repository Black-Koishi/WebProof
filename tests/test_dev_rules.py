import unittest

from backend.domain.contracts import PageElement, PageSnapshot
from backend.domain.state import AgentState
from scripts.support.dev_rules import make_cart_rule, make_dev_decide, make_login_rule


def snapshot(*elements: PageElement, url: str = "http://demo.test") -> PageSnapshot:
    return PageSnapshot(url=url, title="Demo", elements=list(elements), observation_id=1)


class DevelopmentRuleTest(unittest.TestCase):
    def test_login_rule_keeps_original_demo_sequence(self):
        decide = make_dev_decide(use_llm=False, rule=make_login_rule())
        state = AgentState(goal="登录 Demo")

        email = decide(
            snapshot(PageElement(index=1, tag="input", placeholder="Enter your email")),
            state.goal,
            state,
        )
        password = decide(
            snapshot(PageElement(index=2, tag="input", placeholder="Enter your password")),
            state.goal,
            state,
        )
        submit = decide(
            snapshot(PageElement(index=3, tag="button", text="Sign in")),
            state.goal,
            state,
        )
        finish = decide(snapshot(url="http://demo.test/dashboard"), state.goal, state)

        self.assertEqual((email.action, email.text), ("input", "test@test.com"))
        self.assertEqual((password.action, password.text), ("input", "secret123"))
        self.assertEqual(submit.action, "click")
        self.assertEqual((finish.action, finish.verdict), ("finish", "PASS"))

    def test_cart_rule_keeps_original_demo_sequence(self):
        decide = make_cart_rule()
        state = AgentState(goal="完成 Demo 下单")

        add = decide(
            snapshot(PageElement(index=1, tag="button", text="Add to cart")),
            state.goal,
            state,
        )
        checkout = decide(
            snapshot(PageElement(index=2, tag="button", text="Checkout")),
            state.goal,
            state,
        )
        place_order = decide(
            snapshot(PageElement(index=3, tag="button", text="Place order")),
            state.goal,
            state,
        )
        finish = decide(snapshot(url="http://demo.test/success"), state.goal, state)

        self.assertEqual(add.action, "click")
        self.assertEqual(checkout.action, "click")
        self.assertEqual(place_order.action, "click")
        self.assertEqual((finish.action, finish.verdict), ("finish", "PASS"))


if __name__ == "__main__":
    unittest.main()
