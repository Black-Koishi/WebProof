# -*- coding: utf-8 -*-
"""验证：Anthropic 支持——客户端工厂分流 + OpenAI 路径未被 langchain-core 升级破坏。"""
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

API = "http://localhost:8010"


def call(method, path, body=None, timeout=90):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


# 1. 后端客户端工厂分流验证（直接 import 检查，不联网）
from backend.services.settings_service import build_client
from langchain_openai import ChatOpenAI
from langchain_anthropic import ChatAnthropic

c_openai = build_client("agent", model_name="m", base_url="https://api.deepseek.com", api_key="k")
c_anthropic = build_client("agent", model_name="claude-sonnet-4-20250514", base_url="https://api.anthropic.com", api_key="k")
print("OpenAI 分流 ->", type(c_openai).__name__, "| Anthropic 分流 ->", type(c_anthropic).__name__)
assert isinstance(c_openai, ChatOpenAI)
assert isinstance(c_anthropic, ChatAnthropic)
print("客户端工厂分流 OK")

# 2. 用当前 DB 配置测连接（OpenAI 路径，验证 langchain-core 升级没破坏运行时）
cfg = call("GET", "/api/settings/models")
agent = cfg["agent"]
print("当前 Agent 配置:", agent["model_name"], agent["base_url"], "source=", agent["source"])
if agent.get("api_key_configured"):
    try:
        result = call("POST", "/api/settings/models/agent/test", {
            "enabled": True, "model_name": agent["model_name"],
            "base_url": agent["base_url"], "api_key": "****",
        })
        print("测试连接结果:", result)
    except Exception as e:
        print("测试连接异常:", type(e).__name__, str(e)[:200])
else:
    print("Agent 密钥未配置（环境变量模式），跳过联网测试")
