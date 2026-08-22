"""把领域 Action 映射为浏览器 Adapter 的确定性操作。"""
from backend.domain.contracts import Action
from backend.domain.state import AgentState, RunStep
from backend.infra.browser_adapter import BrowserAdapter


class StaleObservationError(RuntimeError):
    """坐标动作引用的观察已经不是当前页面。"""


class ActionExecutor:
    """无业务判断的动作执行器；只负责动作契约和 Adapter 调用。"""

    def __init__(self, browser: BrowserAdapter):
        """绑定当前测试执行独占的浏览器 Adapter。"""
        self.browser = browser

    def execute(self, action: Action, state: AgentState, _step: RunStep) -> None:
        """校验观察时效后，把领域动作映射到浏览器方法。"""
        if action.action in ("click_at", "drag_path"):
            current_observation = (
                state.page_snapshot.observation_id if state.page_snapshot is not None else None
            )
            if action.observation_id != current_observation:
                raise StaleObservationError(
                    f"观察已变化：动作引用 {action.observation_id}，当前为 {current_observation}"
                )

        browser = self.browser
        if action.action == "navigate":
            browser.navigate(action.text or "/")
        elif action.action == "click":
            if action.dialog_response:
                browser.set_dialog_policy(action.dialog_response)
            browser.click(action.element_id)
        elif action.action == "click_at":
            browser.click_at(action.x, action.y)
        elif action.action == "input":
            browser.input(action.element_id, action.text or "")
        elif action.action == "press":
            browser.press(action.text or "Enter", element_id=action.element_id)
        elif action.action == "hover":
            browser.hover(action.element_id)
        elif action.action == "dblclick":
            browser.dblclick(action.element_id)
        elif action.action == "select":
            browser.select_option(action.element_id, action.text or "")
        elif action.action == "upload":
            browser.upload(action.element_id, action.text or "")
        elif action.action == "drag":
            browser.drag(action.element_id, action.target_element_id)
        elif action.action == "drag_path":
            browser.drag_path([point.model_dump() for point in action.path])
        elif action.action == "right_click":
            browser.right_click(action.element_id)
        elif action.action == "scroll":
            browser.scroll(action.text or "down")
        elif action.action == "wait":
            browser.wait(int(action.text or 500))
