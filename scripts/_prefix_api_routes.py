# -*- coding: utf-8 -*-
"""一次性脚本：routes.py 所有 API 路由加 /api 前缀（SPA 同域托管需要）。"""
import re
from pathlib import Path

p = Path("backend/api/routes.py")
src = p.read_text(encoding="utf-8")

# @app.get("/x") / post / put → /api/x（mount 的 /screenshots 不在此列，是 app.mount 不是装饰器）
src = re.sub(r'@app\.(get|post|put|delete)\("/(?!api/)', r'@app.\1("/api/', src)

p.write_text(src, encoding="utf-8")
print("done")
