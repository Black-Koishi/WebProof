"""One structured model-call policy shared by planning and judging adapters."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Callable, Generic, TypeVar

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ValidationError


T = TypeVar("T", bound=BaseModel)
_STRUCTURED_PARSE_ERRORS = (ValidationError, OutputParserException, json.JSONDecodeError)


# LangChain 0.3+ defaults to OpenAI's ``json_schema`` response format.  Many
# OpenAI-compatible providers implement tool calling or JSON mode but reject
# that newer response-format type.  Cache the first working mode per provider
# and model so one compatibility probe is enough for the whole process.
_structured_output_methods: dict[tuple[str, str, str], str] = {}


@dataclass(frozen=True)
class ModelTelemetry:
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0


@dataclass(frozen=True)
class StructuredResult(Generic[T]):
    value: T
    telemetry: ModelTelemetry


class StructuredOutputError(ValueError):
    """The provider responded, but one schema-aware repair could not validate it."""

    def __init__(self, schema_name: str, detail: str):
        """保留目标 Schema 和最终修复失败的校验详情。

        Args:
            schema_name: 用于诊断信息的输出结构名称。
            detail: 结构化输出校验失败的详细信息。
        """
        self.schema_name = schema_name
        self.detail = detail
        super().__init__(f"{schema_name} 结构化输出校验失败：{detail}")


def _is_transient(exc: Exception) -> bool:
    """识别仅允许短暂重试一次的超时、429 和 5xx。

    Args:
        exc: 当前捕获到的异常。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    if isinstance(exc, TimeoutError) or "timeout" in type(exc).__name__.casefold():
        return True
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status == 429 or (isinstance(status, int) and 500 <= status <= 599)


def is_transient_model_error(exc: BaseException) -> bool:
    """Recognize transient provider failures even after adapter layers wrap them.

    Decision adapters add domain context with ``raise ... from exc``. Walking that
    cause chain keeps timeout/429/5xx recovery reliable without treating auth or
    invalid-request errors as recoverable.

    Args:
        exc: 当前捕获到的异常。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, Exception) and _is_transient(current):
            return True
        current = current.__cause__ or current.__context__
    return False


def _invoke_with_retry(call: Callable[[], object], sleep_fn: Callable[[float], None]):
    """瞬态故障短退避后重试一次，其他异常直接抛出。

    Args:
        call: 实际发起模型请求的回调。
        sleep_fn: 重试退避时使用的等待函数。

    Returns:
        模型请求回调返回的原始结果。
    """
    try:
        return call()
    except Exception as exc:
        if not _is_transient(exc):
            raise
        sleep_fn(0.35)
        return call()


def _usage(raw) -> tuple[int, int]:
    """兼容读取 LangChain 响应中的输入输出 token。

    Args:
        raw: 模型返回的原始内容。

    Returns:
        按函数约定排列的结果元组。
    """
    usage = getattr(raw, "usage_metadata", None) or {}
    return int(usage.get("input_tokens", 0) or 0), int(usage.get("output_tokens", 0) or 0)


def _parse_json(content: str) -> dict:
    """解析纯 JSON 或被 Markdown 代码块包裹的 JSON。

    Args:
        content: 需要解析或发送的原始内容。

    Returns:
        处理得到的结构化数据。
    """
    value = content.strip()
    if value.startswith("```"):
        lines = value.splitlines()
        value = "\n".join(lines[1:-1])
        if value.lstrip().startswith("json"):
            value = value.lstrip()[4:].lstrip()
    return json.loads(value)


def _raw_output(raw) -> str:
    """Extract model JSON from content or a tool-call payload for repair diagnostics.

    Args:
        raw: 模型返回的原始内容。

    Returns:
        处理得到的文本。
    """
    content = getattr(raw, "content", "")
    if isinstance(content, str) and content.strip():
        return content
    if content:
        return json.dumps(content, ensure_ascii=False)
    tool_calls = getattr(raw, "tool_calls", None) or []
    if tool_calls:
        args = tool_calls[0].get("args", tool_calls[0])
        return args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
    additional = getattr(raw, "additional_kwargs", None) or {}
    legacy_calls = additional.get("tool_calls") or []
    if legacy_calls:
        args = legacy_calls[0].get("function", {}).get("arguments", "")
        return args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
    return ""


def _result_parts(result) -> tuple[object, object, Exception | None]:
    """统一 LangChain include_raw 与直接解析结果两种形态。

    Args:
        result: 待验证或待转换的处理结果。

    Returns:
        按函数约定排列的结果元组。
    """
    if isinstance(result, dict):
        return result.get("raw"), result.get("parsed"), result.get("parsing_error")
    return None, result, None


def _validate_result(schema: type[T], result) -> T:
    """优先使用已解析值，必要时从原始响应重新进行领域校验。

    Args:
        schema: 模型结构化输出必须满足的数据模型。
        result: 待验证或待转换的处理结果。

    Returns:
        数据库操作回调返回的原始结果。
    """
    raw, parsed, parsing_error = _result_parts(result)
    if isinstance(parsed, schema):
        return parsed
    if parsed is not None:
        return schema.model_validate(parsed)
    output = _raw_output(raw)
    if output:
        # A provider parser can reject near-valid JSON before our domain-level
        # safe normalizers run. Re-validate the raw object through Pydantic.
        return schema.model_validate(_parse_json(output))
    if parsing_error is not None:
        raise parsing_error
    raise ValueError("模型没有返回可解析的结构化内容")


def clear_structured_output_cache() -> None:
    """Forget negotiated structured-output modes (primarily for tests/settings changes).

    Returns:
        无返回值。
    """
    _structured_output_methods.clear()


def _model_key(llm) -> tuple[str, str, str]:
    """生成结构化输出能力协商的进程内缓存键。

    Args:
        llm: 要调用的语言模型客户端。

    Returns:
        按函数约定排列的结果元组。
    """
    return (
        type(llm).__name__,
        str(getattr(llm, "openai_api_base", "") or getattr(llm, "anthropic_api_url", "") or "").rstrip("/"),
        str(getattr(llm, "model_name", "") or ""),
    )


def _candidate_methods(llm) -> list[str]:
    """按供应商能力排序结构化输出候选方式。

    Args:
        llm: 要调用的语言模型客户端。

    Returns:
        处理得到的结果列表。
    """
    key = _model_key(llm)
    base_url = key[1].casefold()
    client_kind = key[0].casefold()
    if "anthropic" in client_kind or "anthropic.com" in base_url:
        # Anthropic 原生接口没有 OpenAI 的 response_format：只支持 tool calling
        # 方式的结构化输出（langchain 用 function_calling 实现）。
        methods = ["function_calling", "json_schema", "json_mode"]
    elif "api.deepseek.com" in base_url:
        # DeepSeek supports ``json_object`` but not OpenAI's newer ``json_schema``
        # response type. Its thinking mode can also reject forced ``tool_choice``,
        # so JSON mode is the most compatible first choice for this provider.
        methods = ["json_mode", "function_calling", "json_schema"]
    else:
        methods = ["json_schema", "function_calling", "json_mode"]
    cached = _structured_output_methods.get(key)
    if cached in methods:
        methods.remove(cached)
        methods.insert(0, cached)
    return methods


def _status_code(exc: Exception) -> int | None:
    """从直接异常或其响应对象中提取 HTTP 状态码。

    Args:
        exc: 当前捕获到的异常。

    Returns:
        提取到的 HTTP 状态码；不存在时返回 `None`。
    """
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if isinstance(status, int) else None


def _is_mode_unavailable(exc: Exception) -> bool:
    """Only negotiate on explicit provider capability errors, never auth/input errors.

    Args:
        exc: 当前捕获到的异常。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    text = str(exc).casefold()
    if _status_code(exc) not in (None, 400, 404, 422):
        return False
    capability = any(token in text for token in (
        "response_format type is unavailable",
        "response_format is unavailable",
        "unsupported response_format",
        "response_format is not supported",
        "does not support response_format",
        "json_schema is not supported",
        "json schema is not supported",
        "tool_choice is unavailable",
        "unsupported tool_choice",
        "tool_choice is not supported",
        "does not support tool_choice",
        "tools are not supported",
        "function calling is not supported",
        "json mode is not supported",
    ))
    if "tool_choice" in text and any(
        token in text for token in ("does not support", "not supported", "unavailable", "unsupported")
    ):
        capability = True
    return capability


def _messages_for_method(messages: list, schema: type[T], method: str) -> list:
    """为 JSON mode 显式追加 Schema 约束，其他模式保持原消息。

    Args:
        messages: 发送给模型的结构化消息。
        schema: 模型结构化输出必须满足的数据模型。
        method: 当前尝试的结构化输出调用方式。

    Returns:
        处理得到的结果列表。
    """
    if method != "json_mode":
        return messages
    schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    return [*messages, HumanMessage(content=(
        "只返回一个 JSON 对象，必须符合下面的 JSON Schema；不要使用 Markdown，也不要解释。\n"
        + schema_json
    ))]


def invoke_structured(
    llm,
    schema: type[T],
    messages: list,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> StructuredResult[T]:
    """Negotiate structured output, retry transients once, and repair parsing once.

    Args:
        llm: 要调用的语言模型客户端。
        schema: 模型结构化输出必须满足的数据模型。
        messages: 发送给模型的结构化消息。
        sleep_fn: 重试退避时使用的等待函数。

    Returns:
        已通过目标数据模型校验并包含调用指标的结构化结果。
    """
    started = time.monotonic()
    result = None
    methods = _candidate_methods(llm)
    for index, method in enumerate(methods):
        structured = llm.with_structured_output(
            schema,
            include_raw=True,
            method=method,
        )
        method_messages = _messages_for_method(messages, schema, method)
        try:
            result = _invoke_with_retry(
                lambda: structured.invoke(method_messages),
                sleep_fn,
            )
            _structured_output_methods[_model_key(llm)] = method
            break
        except _STRUCTURED_PARSE_ERRORS as exc:
            # Some provider/parser combinations raise locally instead of honoring
            # include_raw=True and returning {raw, parsed, parsing_error}. Treat
            # both shapes identically so the schema-aware repair still runs.
            result = {"raw": None, "parsed": None, "parsing_error": exc}
            _structured_output_methods[_model_key(llm)] = method
            break
        except Exception as exc:
            if index == len(methods) - 1 or not _is_mode_unavailable(exc):
                raise
    if result is None:  # defensive; the loop either returns a result or raises
        raise RuntimeError("没有可用的结构化输出方式")
    raw, _, _ = _result_parts(result)
    input_tokens, output_tokens = _usage(raw)
    try:
        parsed = _validate_result(schema, result)
    except Exception as first_error:
        invalid_output = _raw_output(raw)
        repair_prompt = HumanMessage(content=(
            "上一条输出未通过结构校验。只修复列出的字段，保持原动作意图不变；"
            "返回一个符合当前完整 JSON Schema 的 JSON 对象，不要解释。\n"
            f"具体校验错误：\n{str(first_error)[:6000]}\n"
            f"原输出：\n{str(invalid_output)[:12000]}"
        ))
        try:
            repaired = _invoke_with_retry(
                lambda: structured.invoke([*method_messages, repair_prompt]),
                sleep_fn,
            )
        except _STRUCTURED_PARSE_ERRORS as repair_error:
            raise StructuredOutputError(
                schema.__name__, str(repair_error)[:6000]
            ) from repair_error
        repair_raw, _, _ = _result_parts(repaired)
        repair_in, repair_out = _usage(repair_raw)
        input_tokens += repair_in
        output_tokens += repair_out
        try:
            parsed = _validate_result(schema, repaired)
        except Exception as repair_error:
            raise StructuredOutputError(schema.__name__, str(repair_error)[:6000]) from repair_error
    return StructuredResult(
        value=parsed,
        telemetry=ModelTelemetry(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=round((time.monotonic() - started) * 1000),
        ),
    )
