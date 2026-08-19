"""LLM 决策层：PageSnapshot + 目标 → 下一步 Action。

"""
import json
import os

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from backend.contracts import Action, PageSnapshot

load_dotenv()

_llm_cache: dict = {}


def _parse_json_response(content: str) -> dict | list:
    """去掉 markdown 代码块包裹后解析 JSON。"""
    content = content.strip()
    if content.startswith("```"):
        content = content.strip("`")
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content)


def get_llm():
    """按环境变量创建（并缓存）LLM 实例：LLM_MODEL / LLM_BASE_URL / LLM_API_KEY。

    默认 deepseek-v4-pro：官方 API 已停用 deepseek-chat 旧别名（2026-07）。
    """
    model = os.getenv("LLM_MODEL", "deepseek-v4-pro")
    base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com") or None
    api_key = os.getenv("LLM_API_KEY", "")
    key = (model, base_url, api_key)
    if key not in _llm_cache:
        _llm_cache[key] = ChatOpenAI(
            model=model,
            api_key=api_key or "not-needed",
            base_url=base_url,
            request_timeout=60.0,
        )
    return _llm_cache[key]


SYSTEM_PROMPT = """你是 Web 测试 Agent。根据「测试目标」「当前页面快照」「已执行动作历史」和「上轮计划进展」，持续判断页面状态并决定下一步动作。

语义理解贯穿整个流程：每轮都必须显式输出你的语义状态，而不是只在最后判断成功与否。

只输出一个 JSON 对象，不要输出任何其他文字：
{"state_summary": "当前页面状态的一句话理解", "plan_progress": [{"step": "登录", "status": "completed", "evidence": "页面右上角显示用户名"}], "replan": null, "action": "click", "element_id": 3, "target_element_id": null, "text": null, "reason": "简短中文原因", "verdict": null, "evidence": [], "evidence_refs": [], "needs_more_evidence": false, "evidence_obtainable": true, "dialog_response": null}

规则：
1. 动作只能是 navigate / click / input / press / hover / dblclick / select / upload / drag / right_click / scroll / wait / finish。
   拖拽场景用 drag：element_id=拖拽源元素，target_element_id=目标位置元素（两者都必填，
   缺目标拖拽会失败）。右键菜单/右键触发的热区用 right_click：element_id=目标元素。
   scroll 支持方向 text：down/up（垂直）或 left/right（水平，宽表格/横排内容需左右滚动）。
2. click / input / hover / dblclick / select 必须使用快照里的 element_id（该 id 只对本次快照有效）；input 必须给出 text。
3. press：发送真实键盘按键，text 为按键名或空格分隔的按键序列
   （如 "ArrowRight ArrowRight ArrowRight" 一次发送多次；和弦 "Control+a" 不加空格）。
   input 只负责输入文本，不会触发提交；需要回车提交输入框内容时，必须显式
   press + text="Enter"。判断方法：历史里没有 press 记录 = 回车还没被发送过。
   按键作用于当前焦点元素。注意两个通用浏览器行为：
   - 聚焦输入框后按 Enter 会触发表单提交（页面刷新）——除非测试目标明确要求
     向该输入框输入文本，否则不要预先点击/聚焦输入框。按键测试类场景（页面
     监听键盘事件并显示结果）焦点保持在页面本身即可，按键会冒泡到页面监听器。
   - element_id 仅当目标要求操作特定控件时使用（如调整 range 滑块）；不要因为
     页面上有输入框就默认聚焦它。
4. select：只用于原生 <select> 下拉框，text 为要选中的 option 的 value 或可见文本
   （快照里该元素的 options 字段列出了全部选项）。自定义下拉（div 模拟的
   combobox/listbox）不是 select——用 click 流程：点击展开 → 重新观察 → 点击选项。
   文件上传（<input type=file>）用 upload 动作：text 为要写入文件的内容
   （如 "hello world"）；不要用 input 往文件输入框填路径（无效）。
5. hover：把鼠标悬停到元素上。悬停后才显示的控件（删除按钮、下拉菜单等），
   先 hover 到该条目可见的元素（label 文本、条目行），重新观察拿新快照后再
   click 目标控件。不要 hover visible=false 的元素（0×0 无法悬停，会报错）。
6. dblclick：双击元素。进入编辑模式等双击交互用 dblclick（连续 click 两次
   不会触发 dblclick 事件）。双击后重新观察，编辑输入框会出现。
7. 浏览器确认弹窗（confirm/prompt）：点击后可能弹窗，默认被点「确定」（OK，空文本）。
   快照 dialogs 的 handled 字段说明弹窗被如何处理。
   - 测试目标是「取消」路径（Cancel）→ click 附 dialog_response="dismiss"。
   - 测试目标是「输入文本并确认」（prompt 弹窗）→ click 附 dialog_response="要输入的文本"，
     例如 dialog_response="Hello Agent"。页面结果会如实反映输入内容。
   - 若发现 prompt 被空文本接受（handled=accepted(empty)）而目标要求输入文本，
     不要 finish：重新点击触发按钮并带 dialog_response=文本。
   alert 弹窗只有确定，无需处理；观察结果看快照 dialogs 与页面文本。
7. 快照里 input 的 text 字段 = 当前已填值；input 是替换语义（自动清空原有内容后
   填入新值），向已有内容的输入框填新值（编辑文本、改数量）直接 input 即可。
   快照里 checkbox/radio 的 checked 字段 = 当前勾选状态（true/false）——
   判断勾选是否生效直接看该字段，不要反复点击同一复选框或靠筛选视图猜测。
   parent_text = 该控件所属条目（列表行）的文本：区分同类型多个控件时
   （如哪个复选框/按钮属于哪个 Todo），用 parent_text 定位，不要按顺序猜。
8. plan_progress 是「测试目标拆解出的子目标」进展：
   - 子目标列表保持稳定，不要每轮重新拆解或改名；只有当页面出现明确新证据（如结账前必须先填配送地址）时才用 replan 说明并增补子目标。
   - 每轮更新各子目标 status：pending / in_progress / completed / failed；completed 必须附页面证据。
9. 不确定时默认继续探索（观察/滚动/尝试入口），不要急着 finish。
   只要还有可尝试的操作（如尚未发送的按键、未悬停的控件、未点击的入口），
   就不算「环境无法获得证据」——先尝试再观察。只有当真正依赖外部条件
   （如结果依赖人工审批）时才可 finish + verdict=REVIEW。
10. 目标全部达成且页面证据明确 → finish + verdict=PASS + evidence_refs；页面明确表明
    目标无法达成 → finish + verdict=FAIL + evidence_refs。
    evidence_refs 是结构化证据引用（系统核验真实性，没有有效引用会被判 REVIEW）：
    - 每条引用格式：{"observation_id": 快照中的 observation_id, "source_type": "element"|"url"|"title"|"body", "source_id": 元素 index（仅 element 时必填）, "claim": "该事实说明什么"}
    - 引用必须来自真实观察（当前或历史快照），禁止编造 observation_id 或不存在的元素。
    - element 引用示例（source_id 必填）：{"observation_id": 5, "source_type": "element", "source_id": 3, "claim": "页面显示订单创建成功"}
    - url/title/body 引用不需要 source_id；正文长度增长、统计变化类事实用 body：
      {"observation_id": 5, "source_type": "body", "claim": "滚动后正文长度增加 2006 字符"}
    evidence 字段可保留自由文本解释（不核验，仅展示）。
    finish 时 plan_progress 状态必须与 verdict 一致：PASS → 所有子目标 completed 且附证据；
    FAIL → 失败的子目标标 failed。不要出现 verdict=PASS 但还有子目标 in_progress。
11. 非 finish 动作 verdict 必须为 null。
12. 参考已执行历史，不要重复已完成的步骤。
13. 快照 page_info 中的 delta 字段 = 本次观察相对上次的客观变化
    （elements_delta=元素数量增减，text_delta=正文长度增减，
    text_changed=正文内容是否变化——即使长度相同）。
    判断「动态加载/滚动产生新内容/内容新增」时以该数值为准：
    数值 > 0 即内容确实新增（哪怕页面上没有显眼的加载动画）；
    不要凭记忆或感觉判断内容是否变化。
    判断「拖拽/交换/排序是否生效」：正文内容变化（text_changed=true，即使长度相同）
    或元素文本顺序变化 = 状态已改变。以「第一次观察到的初始状态」为锚点对比，
    不要凭记忆把当前状态误当初始状态。
    具体判定：初始正文 'A B'，拖拽后变为 'B A' → 交换已发生（达成目标）；
    元素 index 是每次观察重新枚举的位置序号，交换后内容会对应新的 index，
    不要用「index 是否变化」否定交换，要以文本/顺序的变化为准。
    达成语义：整个过程中的**任意一次**观察 delta>0（或正文/元素明显增加）
    即证明「产生了新内容」——不需要每次滚动都必须新增。
    滚动到底后 delta=0 是内容耗尽/加载完毕，这本身不是失败：
    回顾历史观察中的 delta>0 证据来确认目标已达成，然后如实判定（PASS/FAIL/REVIEW）。
    注意：viewports_below / scrollable 基于「当前已加载内容」的高度计算——
    动态加载页面（无限滚动）中 viewports_below=0 只表示当前内容滚完，
    **不代表页面最终到底**，更不能用它断言「页面没有更多内容」。
    判断是否还有新内容：继续滚动并观察 delta，而不是看 viewports_below。
    滚动页面请用 scroll 动作（每次固定距离，动作后系统自动重新观察）；
    不要用 press 的 PageDown / End / ArrowDown 替代滚动——连续按键会瞬间
    跳过「接近底部触发加载」的位置，动态加载来不及发生，delta=0 是假象。
14. 目标达成的判断要克制：测试目标描述的动作链完成即算达成，不要自行扩展任务。
    例如目标是「点击导航链接完成跳转」——跳转发生（URL/页面变化）即已达成，
    不要在新页面继续寻找链接重复导航；「输入并回车提交」——提交发生即达成。
    只有目标明确要求「在新页面继续操作」时才继续。多做的动作不是更充分，
    而是偏离目标。"""


def decide(
    snapshot: PageSnapshot,
    goal: str,
    history: list | None = None,
    prev_plan_progress: list | None = None,
    stall_count: int = 0,
    assertions: list | None = None,
    nav_hint: str = "",
    initial_summary: str = "",
) -> Action | None:
    """LLM 决策下一步 Action（含语义状态）；失败返回 None（调用方可回退规则 stub）。

    history：已执行步骤列表（RunStep）。prev_plan_progress：上轮子目标进展，
    供 LLM 在其基础上更新而非凭空重写（防止 plan 漂移）。
    stall_count：页面连续观察无变化的次数（停滞检测提示）。
    assertions：硬断言（成功条件）——最终验收标准，LLM 操作方向与 finish 自查依据。
    nav_hint：上次动作后页面 URL 变化的提示（导航已发生的显式信号）。
    initial_summary：初始状态锚点（第一次观察摘要，判断变化以此为准而非记忆）。
    """
    history_text = ""
    if history:
        # 历史压缩：长任务下全量历史会干扰决策，只传最近 5 步详细记录
        recent = history[-5:]
        lines = [
            f"{h.seq}. {h.action} id={h.element_id} text={h.text} -> {h.status} | {h.reason}"
            for h in recent
        ]
        if len(history) > 5:
            lines.insert(0, f"（更早 {len(history) - 5} 步已省略，以下为最近 {len(recent)} 步）")
        history_text = "\n\n已执行动作历史：\n" + "\n".join(lines)
    plan_text = ""
    if prev_plan_progress:
        plan_text = (
            "\n\n上轮计划进展：\n"
            + json.dumps([p.model_dump() if hasattr(p, "model_dump") else p
                          for p in prev_plan_progress], ensure_ascii=False)
        )
    # 失败软提示：上一步失败必须让 LLM 看到失败详情并换策略（不靠 retry_count 数字）
    hint_text = ""
    if history:
        consecutive = 0
        for h in reversed(history):
            if h.status == "ok":
                break
            consecutive += 1
        if consecutive >= 2:
            hint_text = (
                f"\n\n⚠️ 已连续失败 {consecutive} 步（最近失败：{history[-1].reason}）。"
                "不要重复刚才的动作；基于当前快照重新评估页面状态，换一种策略。"
            )
        elif consecutive == 1:
            hint_text = (
                f"\n\n⚠️ 上一步执行失败：{history[-1].reason}。"
                "不要重复相同动作；先重新观察页面状态再决定下一步。"
            )
    if stall_count >= 5:
        hint_text += (
            f"\n\n⚠️ 页面连续 {stall_count} 次观察无变化，可能已停滞。"
            "不要重复刚才的动作；重新评估目标进展并换一种策略。"
            "若确认目标确实无法推进，finish 并如实报告（FAIL 或 REVIEW）。"
        )

    # 快照观察质量：viewport 优先——只给 LLM 视口内/附近的元素 + 页面概览，
    # 而不是整页全量（相关信息优先，非字符截断）。index 完整保留，仅显示裁剪。
    elements = snapshot.elements
    showing = [e for e in elements if e.viewport in ("in", "near")]
    hidden = len(elements) - len(showing)
    snapshot_view = snapshot.model_copy(update={"elements": showing})
    page_hint = ""
    info = snapshot.page_info or {}
    if info:
        parts = [
            f"交互元素 {info.get('interactive_total', len(elements))} 个",
            f"当前显示 {len(showing)} 个（视口及附近）",
        ]
        if hidden:
            parts.append(f"已隐藏 {hidden} 个视口外元素")
        parts.append(
            f"上方约 {info.get('viewports_above', 0)} 屏、下方约 {info.get('viewports_below', 0)} 屏"
        )
        if info.get("scrollable"):
            parts.append("可滚动探索（scroll 动作）")
        page_hint = "\n\n页面概览：" + "；".join(parts) + "。"

    # 硬断言（成功条件）进上下文：最终验收标准——操作方向与 finish 自查依据
    assertions_text = ""
    if assertions:
        lines = []
        for a in assertions:
            if a.kind == "url_contains":
                lines.append(f"URL 包含 '{a.target}'")
            elif a.kind == "text_visible":
                lines.append(f"页面可见文本 '{a.target}'")
            elif a.kind == "element_visible":
                lines.append(f"元素 role='{a.role}' name='{a.name}' 可见")
        assertions_text = (
            "\n\n成功条件（硬断言，由系统在 finish 后确定性执行，LLM 不可更改）：\n"
            + "\n".join(f"- {x}" for x in lines)
            + "\n你的操作应以满足这些条件为方向；finish 前自查：这些条件当前是否已满足？"
              "若目标已达成但成功条件未满足，不要 finish——继续操作直到满足，"
              "或 finish + verdict=FAIL 并说明哪条未满足。"
        )
    try:
        initial_text = (
            f"\n\n初始状态（第一次观察，判断变化以此锚点为准，勿凭记忆）：\n{initial_summary}"
            if initial_summary else ""
        )
        response = get_llm().invoke([
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(
                content=f"测试目标：{goal}\n\n当前页面快照：\n"
                        f"{snapshot_view.model_dump_json(ensure_ascii=False)}"
                        f"{history_text}{plan_text}{page_hint}{assertions_text}"
                        f"{nav_hint}{initial_text}{hint_text}"
            ),
        ])
        return Action(**_parse_json_response(response.content.strip()))
    except Exception as e:
        print(f"[llm] 决策失败，回退规则 stub：{e}")
        return None


# ── 视觉裁决层（finish 时可选启用，独立于文本决策）────────
# env：VISION_MODEL / VISION_BASE_URL / VISION_API_KEY（OpenAI 兼容，
# 如硅基流动 Qwen/Qwen2.5-VL-72B-Instruct）；未配置则视觉裁决关闭。
_vision_cache: dict = {}


def vision_enabled() -> bool:
    return bool(os.getenv("VISION_API_KEY") and os.getenv("VISION_MODEL"))


def get_vision_llm():
    model = os.getenv("VISION_MODEL", "")
    base_url = os.getenv("VISION_BASE_URL", "") or None
    api_key = os.getenv("VISION_API_KEY", "")
    key = (model, base_url, api_key)
    if key not in _vision_cache:
        _vision_cache[key] = ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url=base_url,
            request_timeout=60.0,
        )
    return _vision_cache[key]


VISION_PROMPT = """你是 Web 测试的视觉验证器。根据「测试目标」和「页面截图」，独立判断目标是否达成。

- 你看到的截图是页面真实状态，以图为准。
- 可能有多张截图：第一张=初始状态，最后一张=最终状态——判断「变化类」目标
  （拖拽交换、位置变化、内容增减）时对比前后两张图。
- 参考文本 Agent 的判断，但不可盲信——文本判断对空间/布局类状态（拖拽交换、
  位置变化、样式状态）可能不可靠，你直接看图判断。
- PASS：图中明确显示目标达成（如拖拽后 A、B 位置已互换）。
- FAIL：图中明确显示目标未达成。
- REVIEW：图中证据不足，无法确定。

只输出一个 JSON 对象，不要输出任何其他文字：
{"verdict": "PASS", "reason": "简短理由", "evidence": ["图中观察到的具体事实"]}"""


def evaluate_visual(
    images: list | str,
    goal: str,
    text_verdict: str,
    assertion_context: str = "",
) -> dict | None:
    """视觉独立裁决：截图（一张或前后多张）+ 目标 + 文本判断 → PASS/FAIL/REVIEW。

    assertion_context：硬断言结果摘要（确定性验证通道的期望态，图中必须满足）。
    返回 {"verdict", "reason", "evidence"}；失败返回 None（调用方回退文本判断）。
    """
    if isinstance(images, str):
        images = [images]
    assertion_text = ""
    if assertion_context:
        assertion_text = (
            f"\n\n确定性断言结果（代码执行）：{assertion_context}\n"
            "若图中状态与断言结果矛盾，以图为准并如实说明。"
        )
    try:
        content: list = [{
            "type": "text",
            "text": f"测试目标：{goal}\n\n文本 Agent 的判断：{text_verdict}（仅供参考，"
                    f"以你看到的图为准）{assertion_text}\n\n请根据截图独立裁决。",
        }]
        for i, img in enumerate(images):
            label = "第一张（初始状态）：" if i == 0 and len(images) > 1 else "当前截图："
            content.append({"type": "text", "text": label})
            content.append({"type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{img}"}})
        response = get_vision_llm().invoke([
            SystemMessage(content=VISION_PROMPT),
            HumanMessage(content=content),
        ])
        data = _parse_json_response(response.content.strip())
        if data.get("verdict") not in ("PASS", "FAIL", "REVIEW"):
            raise ValueError(f"非法 verdict: {data.get('verdict')}")
        return {
            "verdict": data["verdict"],
            "reason": data.get("reason", ""),
            "evidence": data.get("evidence", []),
        }
    except Exception as e:
        print(f"[llm] 视觉裁决失败，回退文本判断：{e}")
        return None
