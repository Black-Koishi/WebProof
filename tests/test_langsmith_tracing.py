import os
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from backend.domain.state import AgentState
from backend.services import langsmith_tracing
from backend.services import runtime as runtime_module
from backend.services.runtime import QARuntime


class LangSmithConfigTest(unittest.TestCase):
    def test_tracing_requires_both_switch_and_api_key(self):
        with patch.dict(os.environ, {
            "LANGSMITH_TRACING": "true",
            "LANGSMITH_API_KEY": "",
        }):
            config = langsmith_tracing.get_langsmith_config()

        self.assertFalse(config.enabled)

    def test_config_reads_project_endpoint_workspace_and_sampling(self):
        with patch.dict(os.environ, {
            "LANGSMITH_TRACING": "yes",
            "LANGSMITH_API_KEY": "lsv2-test",
            "LANGSMITH_PROJECT": "qa-dev",
            "LANGSMITH_ENDPOINT": "https://eu.api.smith.langchain.com",
            "LANGSMITH_WORKSPACE_ID": "workspace-1",
            "LANGSMITH_TRACING_SAMPLING_RATE": "0.25",
        }):
            config = langsmith_tracing.get_langsmith_config()

        self.assertTrue(config.enabled)
        self.assertEqual(config.project, "qa-dev")
        self.assertEqual(config.endpoint, "https://eu.api.smith.langchain.com")
        self.assertEqual(config.workspace_id, "workspace-1")
        self.assertEqual(config.sampling_rate, 0.25)

    def test_invalid_sampling_rate_falls_back_to_full_sampling(self):
        with patch.dict(os.environ, {
            "LANGSMITH_TRACING_SAMPLING_RATE": "invalid",
        }):
            self.assertEqual(langsmith_tracing.get_langsmith_config().sampling_rate, 1.0)


class LangSmithSanitizationTest(unittest.TestCase):
    def test_sanitizer_omits_images_and_secrets_without_mutating_source(self):
        image_data = "data:image/png;base64," + ("a" * 5000)
        payload = {
            "api_key": "secret-key",
            "messages": [{"image_url": {"url": image_data}}],
            "state": {"initial_screenshot": "b" * 5000},
            "body_text": "保留用于排查的页面文本",
            "raw": "保留模型原始文本",
        }

        sanitized = langsmith_tracing.sanitize_trace_payload(payload)

        self.assertEqual(sanitized["api_key"], "[REDACTED]")
        self.assertIn("IMAGE_DATA_OMITTED", sanitized["messages"][0]["image_url"]["url"])
        self.assertIn("IMAGE_DATA_OMITTED", sanitized["state"]["initial_screenshot"])
        self.assertEqual(sanitized["body_text"], "保留用于排查的页面文本")
        self.assertEqual(sanitized["raw"], "保留模型原始文本")
        self.assertEqual(payload["api_key"], "secret-key")
        self.assertEqual(payload["messages"][0]["image_url"]["url"], image_data)

    def test_sanitizer_expands_dataclass_state_before_removing_image_data(self):
        state = AgentState(
            goal="检查页面",
            initial_screenshot="c" * 5000,
        )

        sanitized = langsmith_tracing.sanitize_trace_payload({"state": state})

        self.assertEqual(sanitized["state"]["goal"], "检查页面")
        self.assertIn("IMAGE_DATA_OMITTED", sanitized["state"]["initial_screenshot"])


class LangSmithContextTest(unittest.TestCase):
    def test_disabled_context_explicitly_blocks_automatic_tracing(self):
        calls = []

        @contextmanager
        def fake_context(**kwargs):
            calls.append(kwargs)
            yield

        with patch.dict(os.environ, {
            "LANGSMITH_TRACING": "true",
            "LANGSMITH_API_KEY": "",
        }), patch.object(langsmith_tracing, "tracing_context", side_effect=fake_context):
            with langsmith_tracing.langsmith_trace_context():
                pass

        self.assertEqual(calls, [{"enabled": False}])

    def test_enabled_context_uses_sanitized_client_and_correlation_metadata(self):
        calls = []
        client = object()

        @contextmanager
        def fake_context(**kwargs):
            calls.append(kwargs)
            yield

        with patch.dict(os.environ, {
            "LANGSMITH_TRACING": "true",
            "LANGSMITH_API_KEY": "lsv2-test",
            "LANGSMITH_PROJECT": "qa-dev",
        }), patch.object(
            langsmith_tracing, "_build_client", return_value=client
        ), patch.object(langsmith_tracing, "tracing_context", side_effect=fake_context):
            with langsmith_tracing.langsmith_trace_context(
                metadata={"local_run_id": 42, "api_key": "do-not-send"},
                tags=["qa-run"],
            ):
                pass

        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0]["enabled"])
        self.assertIs(calls[0]["client"], client)
        self.assertEqual(calls[0]["project_name"], "qa-dev")
        self.assertEqual(calls[0]["tags"], ["web-test-agent", "qa-run"])
        self.assertEqual(calls[0]["metadata"]["local_run_id"], 42)
        self.assertEqual(calls[0]["metadata"]["api_key"], "[REDACTED]")

    def test_business_exception_is_not_swallowed_by_tracing(self):
        @contextmanager
        def fake_context(**_kwargs):
            yield

        with patch.dict(os.environ, {
            "LANGSMITH_TRACING": "true",
            "LANGSMITH_API_KEY": "lsv2-test",
        }), patch.object(
            langsmith_tracing, "_build_client", return_value=object()
        ), patch.object(langsmith_tracing, "tracing_context", side_effect=fake_context):
            with self.assertRaisesRegex(RuntimeError, "business failed"):
                with langsmith_tracing.langsmith_trace_context():
                    raise RuntimeError("business failed")


class RuntimeLangSmithMetadataTest(unittest.TestCase):
    class Adapter:
        def navigate(self, _url):
            """接受运行时的初始导航，测试中不执行真实浏览器操作。"""

    class Graph:
        def __init__(self):
            """初始化用于记录 LangGraph 调用参数的测试替身。"""
            self.config = None

        def invoke(self, state, config):
            """记录运行配置并直接返回原状态。"""
            self.config = config
            return state

    def test_runtime_adds_stable_run_name_and_local_metadata(self):
        captured = []

        @contextmanager
        def fake_trace_context(**kwargs):
            captured.append(kwargs)
            yield

        runtime = QARuntime(
            self.Adapter(),
            lambda *_: None,
            vision_evaluator=False,
            semantic_evaluator=lambda **_: None,
            trace_metadata={"local_run_id": 42, "project_id": 7},
        )
        graph = self.Graph()
        runtime.graph = graph

        with patch.object(runtime_module, "langsmith_trace_context", side_effect=fake_trace_context):
            result = runtime.run("提交表单")

        self.assertIsInstance(result, AgentState)
        self.assertEqual(graph.config["run_name"], "web-test-agent-run-42")
        self.assertEqual(graph.config["metadata"]["local_run_id"], 42)
        self.assertEqual(graph.config["metadata"]["project_id"], 7)
        self.assertEqual(captured[0]["tags"], ["qa-run"])


if __name__ == "__main__":
    unittest.main()
