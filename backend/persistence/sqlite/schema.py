"""SQLite 表结构和增量迁移。"""
from __future__ import annotations

import sqlite3


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    base_url TEXT DEFAULT 'http://localhost:8000',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT
);

CREATE TABLE IF NOT EXISTS test_cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    start_url TEXT NOT NULL,
    goal TEXT NOT NULL,
    assertions_json TEXT,
    max_steps INTEGER DEFAULT 25,
    timeout INTEGER DEFAULT 120,
    revision INTEGER DEFAULT 1,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY(project_id) REFERENCES projects(id)
);

CREATE TABLE IF NOT EXISTS test_case_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_case_id INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    name TEXT NOT NULL,
    start_url TEXT NOT NULL,
    goal TEXT NOT NULL,
    assertions_json TEXT,
    max_steps INTEGER,
    timeout INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(test_case_id) REFERENCES test_cases(id)
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_case_id INTEGER NOT NULL,
    batch_id INTEGER,
    status TEXT DEFAULT 'queued',
    phase TEXT DEFAULT 'queued',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    started_at TEXT,
    finished_at TEXT,
    duration REAL,
    metrics_json TEXT,
    fail_reason TEXT,
    screenshots_json TEXT,
    assertions_json TEXT,
    tc_snapshot_json TEXT,
    failure_code TEXT DEFAULT '',
    judgment_json TEXT DEFAULT '{}',
    oracle_json TEXT DEFAULT '{}',
    FOREIGN KEY(test_case_id) REFERENCES test_cases(id)
);

CREATE TABLE IF NOT EXISTS test_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    test_case_ids TEXT NOT NULL,
    concurrency INTEGER DEFAULT 1,
    run_configs_json TEXT DEFAULT '{}',
    status TEXT DEFAULT 'running',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,
    FOREIGN KEY(project_id) REFERENCES projects(id)
);

CREATE TABLE IF NOT EXISTS run_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    action TEXT,
    element_id INTEGER,
    target_element_id INTEGER,
    observation_id INTEGER,
    action_data_json TEXT DEFAULT '{}',
    text TEXT,
    url TEXT,
    status TEXT,
    reason TEXT,
    screenshot_path TEXT,
    state_json TEXT DEFAULT '',
    FOREIGN KEY(run_id) REFERENCES runs(id)
);

CREATE TABLE IF NOT EXISTS model_settings (
    kind TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    model_name TEXT NOT NULL DEFAULT '',
    base_url TEXT NOT NULL DEFAULT '',
    api_key TEXT NOT NULL DEFAULT '',
    protocol TEXT NOT NULL DEFAULT 'openai',
    connection_status TEXT NOT NULL DEFAULT 'untested',
    last_error TEXT NOT NULL DEFAULT '',
    last_tested_at TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS run_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    original_status TEXT NOT NULL DEFAULT 'review',
    verdict TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
"""

# ── 初始化与增量迁移 ────────────────────────────────

def migrate(conn: sqlite3.Connection) -> None:
    """建立当前结构并对旧数据库执行幂等升级。

    Args:
        conn: 当前 SQLite 数据库连接。

    Returns:
        无返回值。
    """
    conn.executescript(SCHEMA_SQL)

    project_columns = _columns(conn, "projects")
    _add_missing(conn, project_columns, "base_url",
                 "ALTER TABLE projects ADD COLUMN base_url TEXT DEFAULT 'http://localhost:8000'")
    _add_missing(conn, project_columns, "description",
                 "ALTER TABLE projects ADD COLUMN description TEXT DEFAULT ''")
    _add_missing(conn, project_columns, "archived_at",
                 "ALTER TABLE projects ADD COLUMN archived_at TEXT")

    step_columns = _columns(conn, "run_steps")
    _add_missing(conn, step_columns, "state_json",
                 "ALTER TABLE run_steps ADD COLUMN state_json TEXT DEFAULT ''")
    _add_missing(conn, step_columns, "target_element_id",
                 "ALTER TABLE run_steps ADD COLUMN target_element_id INTEGER")
    _add_missing(conn, step_columns, "observation_id",
                 "ALTER TABLE run_steps ADD COLUMN observation_id INTEGER")
    _add_missing(conn, step_columns, "action_data_json",
                 "ALTER TABLE run_steps ADD COLUMN action_data_json TEXT DEFAULT '{}'")

    run_columns = _columns(conn, "runs")
    _add_missing(conn, run_columns, "batch_id", "ALTER TABLE runs ADD COLUMN batch_id INTEGER")
    _add_missing(conn, run_columns, "tc_snapshot_json",
                 "ALTER TABLE runs ADD COLUMN tc_snapshot_json TEXT")
    if "phase" not in run_columns:
        conn.execute("ALTER TABLE runs ADD COLUMN phase TEXT DEFAULT 'queued'")
        conn.execute(
            "UPDATE runs SET phase=CASE WHEN status='running' THEN 'observing' ELSE 'completed' END"
        )
    if "created_at" not in run_columns:
        conn.execute("ALTER TABLE runs ADD COLUMN created_at TEXT")
        conn.execute("UPDATE runs SET created_at=COALESCE(started_at,CURRENT_TIMESTAMP)")
    _add_missing(conn, run_columns, "failure_code",
                 "ALTER TABLE runs ADD COLUMN failure_code TEXT DEFAULT ''")
    _add_missing(conn, run_columns, "judgment_json",
                 "ALTER TABLE runs ADD COLUMN judgment_json TEXT DEFAULT '{}'")
    _add_missing(conn, run_columns, "oracle_json",
                 "ALTER TABLE runs ADD COLUMN oracle_json TEXT DEFAULT '{}'")

    test_columns = _columns(conn, "test_cases")
    _add_missing(conn, test_columns, "revision",
                 "ALTER TABLE test_cases ADD COLUMN revision INTEGER DEFAULT 1")
    _add_missing(conn, test_columns, "archived_at",
                 "ALTER TABLE test_cases ADD COLUMN archived_at TEXT")

    batch_columns = _columns(conn, "test_batches")
    _add_missing(conn, batch_columns, "run_configs_json",
                 "ALTER TABLE test_batches ADD COLUMN run_configs_json TEXT DEFAULT '{}'")

    model_columns = _columns(conn, "model_settings")
    _add_missing(conn, model_columns, "protocol",
                 "ALTER TABLE model_settings ADD COLUMN protocol TEXT NOT NULL DEFAULT 'openai'")

    conn.execute(
        "INSERT INTO test_case_revisions "
        "(test_case_id,revision,name,start_url,goal,assertions_json,max_steps,timeout,created_at) "
        "SELECT tc.id,COALESCE(tc.revision,1),tc.name,tc.start_url,tc.goal,tc.assertions_json,"
        "tc.max_steps,tc.timeout,COALESCE(tc.created_at,CURRENT_TIMESTAMP) "
        "FROM test_cases tc WHERE NOT EXISTS ("
        "SELECT 1 FROM test_case_revisions r WHERE r.test_case_id=tc.id)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_batch_id ON runs(batch_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_finished_at ON runs(finished_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_test_cases_project_id ON test_cases(project_id)")


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """读取现有表字段，用于幂等判断旧库缺少的列。

    Args:
        conn: 当前 SQLite 数据库连接。
        table: 需要检查或迁移的数据表名称。

    Returns:
        去重后的结果集合。
    """
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _add_missing(conn: sqlite3.Connection, columns: set[str], name: str, sql: str) -> None:
    """仅在字段不存在时执行对应 ALTER TABLE。

    Args:
        conn: 当前 SQLite 数据库连接。
        columns: 需要补充的列定义。
        name: 领域对象的显示名称。
        sql: 要执行的参数化 SQL。

    Returns:
        无返回值。
    """
    if name not in columns:
        conn.execute(sql)
