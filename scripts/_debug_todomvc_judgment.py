# -*- coding: utf-8 -*-
"""诊断：TodoMVC 最近的 run 的最终判断详情。"""
import json
import sqlite3

conn = sqlite3.connect("web_test_agent.db")
conn.row_factory = sqlite3.Row

rows = conn.execute(
    """SELECT r.id, r.status, r.phase, r.fail_reason, r.failure_code, r.judgment_json,
              tc.name AS tc_name
       FROM runs r JOIN test_cases tc ON tc.id = r.test_case_id
       WHERE tc.name LIKE '%TodoMVC%'
       ORDER BY r.id DESC LIMIT 2"""
).fetchall()

for r in rows:
    print(f"===== run {r['id']} | {r['tc_name'][:40]} =====")
    print(f"status={r['status']} phase={r['phase']} failure_code={r['failure_code']}")
    print(f"fail_reason={r['fail_reason']}")
    judgment = json.loads(r["judgment_json"] or "{}")
    sem = judgment.get("semantic")
    vis = judgment.get("visual")
    rr = judgment.get("review_reason")
    print(f"semantic={json.dumps(sem, ensure_ascii=False)[:400] if sem else None}")
    print(f"visual={json.dumps(vis, ensure_ascii=False)[:200] if vis else None}")
    print(f"facts 数量={len(judgment.get('facts', []))}")
    for f in judgment.get("facts", [])[:6]:
        print(f"  fact: {f.get('fact_id')} {f.get('source_type')} value={f.get('value','')[:60]!r}")
    print(f"invalid_evidence={judgment.get('invalid_evidence')}")
    print(f"review_reason={json.dumps(rr, ensure_ascii=False)[:500] if rr else None}")
    print(f"decision_model_error={judgment.get('decision_model_error')}")
    # steps 概要
    steps = conn.execute(
        "SELECT seq, action, status, reason FROM run_steps WHERE run_id=? ORDER BY seq",
        (r["id"],),
    ).fetchall()
    print(f"steps 数={len(steps)}")
    for s in steps[-5:]:
        print(f"  step {s['seq']} {s['action']} {s['status']} | {(s['reason'] or '')[:70]}")
    print()
conn.close()
