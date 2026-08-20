# -*- coding: utf-8 -*-
"""检测后端所有缺 docstring 的函数/类/方法。"""
import ast
from pathlib import Path

for f in sorted(Path("backend").rglob("*.py")):
    src = f.read_text(encoding="utf-8")
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        print(f"{f}: 语法错误 {e}")
        continue
    missing = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if ast.get_docstring(node) is None:
                missing.append((node.lineno, type(node).__name__, node.name))
    if missing:
        print(f"\n{f}  ({len(missing)} 处缺 docstring):")
        for lineno, kind, name in missing:
            print(f"  L{lineno} {kind} {name}")
