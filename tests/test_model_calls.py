import json
import unittest
from unittest.mock import patch

from backend.domain.contracts import Action
from backend.reasoning.model_calls import (
    StructuredOutputError,
    clear_structured_output_cache,
    invoke_structured,
)
from backend.services import settings_service


class RawMessage:
    def __init__(self, content="", input_tokens=0, output_tokens=0):
        self.content = content
        self.usage_metadata = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }


class FakeStructuredInvoker:
    def __init__(self, owner, method):
        self.owner = owner
        self.method = method

    def invoke(self, _messages):
        self.owner.structured_calls += 1
        self.owner.structured_methods.append(self.method)
        self.owner.structured_messages.append(_messages)
        item = self.owner.structured_results[self.method].pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeLLM:
    def __init__(self, structured_results, repair_results=None, *, base_url="https://models.example"):
        if isinstance(structured_results, dict):
            self.structured_results = {
                method: list(results) for method, results in structured_results.items()
            }
        else:
            self.structured_results = {"json_schema": list(structured_results)}
        self.repair_results = list(repair_results or [])
        self.structured_calls = 0
        self.structured_methods = []
        self.structured_messages = []
        self.repair_calls = 0
        self.openai_api_base = base_url
        self.model_name = "test-model"

    def with_structured_output(self, _schema, include_raw=False, method="json_schema"):
        self.include_raw = include_raw
        return FakeStructuredInvoker(self, method)

    def invoke(self, _messages):
        self.repair_calls += 1
        item = self.repair_results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class StructuredModelCallTest(unittest.TestCase):
    def setUp(self):
        clear_structured_output_cache()

    def valid_result(self):
        return {
            "parsed": Action(action="wait", text="100", reason="等待"),
            "raw": RawMessage(input_tokens=11, output_tokens=7),
            "parsing_error": None,
        }

    def test_timeout_retries_once_and_records_usage(self):
        model = FakeLLM([TimeoutError("slow"), self.valid_result()])
        result = invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)
        self.assertEqual(model.structured_calls, 2)
        self.assertEqual(model.repair_calls, 0)
        self.assertEqual(result.telemetry.input_tokens, 11)
        self.assertEqual(result.telemetry.output_tokens, 7)

    def test_non_transient_error_is_not_retried_or_repaired(self):
        model = FakeLLM([ValueError("bad request")])
        with self.assertRaises(ValueError):
            invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)
        self.assertEqual(model.structured_calls, 1)
        self.assertEqual(model.repair_calls, 0)

    def test_parse_failure_allows_exactly_one_repair_call(self):
        invalid = {
            "parsed": None,
            "raw": RawMessage("not json", input_tokens=8, output_tokens=2),
            "parsing_error": ValueError("invalid json"),
        }
        model = FakeLLM([invalid, self.valid_result()])

        result = invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)

        self.assertEqual(result.value.action, "wait")
        self.assertEqual(model.structured_calls, 2)
        self.assertEqual(model.repair_calls, 0)

    def test_near_valid_action_fields_are_normalized_without_a_model_retry(self):
        near_valid = {
            "parsed": None,
            "raw": RawMessage(json.dumps({
                "action": "click",
                "element_id": 3,
                "completion_claim": "achieved",
                "verdict": "PASS",
                "evidence": "按钮已经出现",
                "evidence_refs": [{
                    "observation_id": 2,
                    "source_type": "element",
                    "source_id": 3,
                    "quote": None,
                    "claim": "按钮可见",
                }],
            }, ensure_ascii=False)),
            "parsing_error": ValueError("near-valid Action"),
        }
        model = FakeLLM([near_valid])

        result = invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)

        self.assertEqual(result.value.evidence, ["按钮已经出现"])
        self.assertEqual(result.value.evidence_refs[0].quote, "")
        self.assertIsNone(result.value.completion_claim)
        self.assertIsNone(result.value.verdict)
        self.assertEqual(model.structured_calls, 1)

    def test_unsafe_coordinate_output_is_repaired_with_schema_and_exact_error(self):
        invalid_payload = {
            "action": "drag_path",
            "path": [{"x": 0.1, "y": 0.2}, {"x": 0.8, "y": 0.9}],
            "reason": "拖动",
        }
        validation_error = None
        try:
            Action.model_validate(invalid_payload)
        except Exception as exc:
            validation_error = exc
        invalid = {
            "parsed": None,
            "raw": RawMessage(json.dumps(invalid_payload, ensure_ascii=False)),
            "parsing_error": validation_error,
        }
        repaired = {
            "parsed": Action(
                action="drag_path",
                observation_id=4,
                path=[{"x": 0.1, "y": 0.2}, {"x": 0.8, "y": 0.9}],
                reason="拖动",
            ),
            "raw": RawMessage(input_tokens=5, output_tokens=3),
            "parsing_error": None,
        }
        model = FakeLLM(
            {"json_mode": [invalid, repaired]},
            base_url="https://api.deepseek.com",
        )

        result = invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)

        self.assertEqual(result.value.observation_id, 4)
        self.assertEqual(model.structured_methods, ["json_mode", "json_mode"])
        repair_messages = model.structured_messages[1]
        all_text = "\n".join(str(getattr(item, "content", item)) for item in repair_messages)
        self.assertIn("drag_path 必须携带 observation_id", all_text)
        self.assertIn('"observation_id"', all_text)

    def test_one_failed_structured_repair_raises_a_typed_error(self):
        invalid_payload = {"action": "click_at", "x": 640, "y": 600}
        validation_error = None
        try:
            Action.model_validate(invalid_payload)
        except Exception as exc:
            validation_error = exc
        invalid = {
            "parsed": None,
            "raw": RawMessage(json.dumps(invalid_payload)),
            "parsing_error": validation_error,
        }
        model = FakeLLM([invalid, invalid])

        with self.assertRaises(StructuredOutputError):
            invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)

        self.assertEqual(model.structured_calls, 2)
        self.assertEqual(model.repair_calls, 0)

    def test_direct_validation_error_from_provider_parser_is_repaired(self):
        invalid_payload = {
            "action": "click_at",
            "observation_id": 13,
            "x": 12,
            "y": 304,
            "reason": "点击截图中的按钮",
        }
        direct_error = None
        try:
            Action.model_validate(invalid_payload)
        except Exception as exc:
            direct_error = exc
        repaired = {
            "parsed": Action(
                action="click_at",
                observation_id=13,
                x=0.01,
                y=0.42,
                reason="点击截图中的按钮",
            ),
            "raw": RawMessage(input_tokens=5, output_tokens=3),
            "parsing_error": None,
        }
        model = FakeLLM([direct_error, repaired])

        result = invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)

        self.assertEqual(result.value.x, 0.01)
        self.assertEqual(result.value.y, 0.42)
        self.assertEqual(model.structured_calls, 2)
        repair_text = str(getattr(model.structured_messages[1][-1], "content", ""))
        self.assertIn("less than or equal to 1", repair_text)

    def test_direct_validation_error_during_repair_becomes_typed_error(self):
        invalid_payload = {
            "action": "click_at",
            "observation_id": 13,
            "x": 12,
            "y": 304,
        }
        direct_error = None
        try:
            Action.model_validate(invalid_payload)
        except Exception as exc:
            direct_error = exc
        model = FakeLLM([direct_error, direct_error])

        with self.assertRaises(StructuredOutputError):
            invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)

        self.assertEqual(model.structured_calls, 2)

    def test_unsupported_json_schema_falls_back_and_caches_compatible_method(self):
        unsupported = RuntimeError("400: This response_format type is unavailable now")
        unsupported.status_code = 400
        model = FakeLLM({
            "json_schema": [unsupported],
            "function_calling": [self.valid_result(), self.valid_result()],
        })

        first = invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)
        second = invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)

        self.assertEqual(first.value.action, "wait")
        self.assertEqual(second.value.action, "wait")
        self.assertEqual(
            model.structured_methods,
            ["json_schema", "function_calling", "function_calling"],
        )

    def test_deepseek_uses_json_mode_without_known_bad_schema_or_tool_choice(self):
        model = FakeLLM(
            {"json_mode": [self.valid_result(), self.valid_result()]},
            base_url="https://api.deepseek.com",
        )

        first = invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)
        second = invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)

        self.assertEqual(first.value.action, "wait")
        self.assertEqual(second.value.action, "wait")
        self.assertEqual(
            model.structured_methods,
            ["json_mode", "json_mode"],
        )

    def test_negotiation_can_pass_schema_and_tool_choice_capability_errors(self):
        schema_error = RuntimeError("400: This response_format type is unavailable now")
        schema_error.status_code = 400
        tool_error = RuntimeError("400: Thinking mode does not support this tool_choice")
        tool_error.status_code = 400
        model = FakeLLM({
            "json_schema": [schema_error],
            "function_calling": [tool_error],
            "json_mode": [self.valid_result()],
        })

        result = invoke_structured(model, Action, ["prompt"], sleep_fn=lambda _: None)

        self.assertEqual(result.value.action, "wait")
        self.assertEqual(
            model.structured_methods,
            ["json_schema", "function_calling", "json_mode"],
        )

    def test_connection_probe_exercises_agent_structured_output(self):
        model = FakeLLM(
            {"json_mode": [self.valid_result()]},
            base_url="https://api.deepseek.com",
        )
        current = {
            "kind": "agent",
            "enabled": True,
            "model_name": "deepseek-v4-flash",
            "base_url": "https://api.deepseek.com",
            "api_key": "existing-secret",
        }
        with patch.object(settings_service, "get_effective_config", return_value=current), patch.object(
            settings_service, "ChatOpenAI", return_value=model
        ):
            response = settings_service.test_connection(
                "agent",
                enabled=True,
                model_name="deepseek-v4-flash",
                base_url="https://api.deepseek.com",
                api_key="existing-secret",
            )

        self.assertTrue(response["ok"])
        self.assertEqual(model.structured_methods, ["json_mode"])
        self.assertEqual(model.repair_calls, 0)


if __name__ == "__main__":
    unittest.main()
