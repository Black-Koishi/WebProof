"""SQLite 数据库层：连接 + 四对象 schema（见 docs/project2-final.md §3.4）。

复用项目一模式：get_db_connection() + row_factory=Row；单写者串行，
写操作全局互斥；timeout=30。DB 路径可用环境变量 DSH_TEST_DB 覆盖（测试用）。
"""
import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("WEB_TEST_AGENT_DB", str(ROOT / "web_test_agent.db")))

# 写操作全局互斥（SQLite 单写者）
_write_lock = threading.Lock()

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
    assertions_json TEXT,               -- 可选的确定性断言列表
    max_steps INTEGER DEFAULT 25,
    timeout INTEGER DEFAULT 120,
    revision INTEGER DEFAULT 1,         -- 当前版本号（编辑保存自动 +1）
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
    batch_id INTEGER,                     -- 所属批次（NULL=历史单测/无批次）
    status TEXT DEFAULT 'queued',       -- queued / running / passed / failed / error / review / cancelled
    phase TEXT DEFAULT 'queued',        -- queued / opening / observing / deciding / acting / recovering / verifying / completed
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    started_at TEXT,
    finished_at TEXT,
    duration REAL,
    metrics_json TEXT,                  -- {actions, llm_calls, retries}
    fail_reason TEXT,                   -- 失败/触顶原因（runtime state.fail_reason）
    screenshots_json TEXT,              -- 截图路径列表
    assertions_json TEXT,               -- 断言结果 [(kind, target, ok)]
    tc_snapshot_json TEXT,              -- 运行时测试用例配置快照（不可变）
    failure_code TEXT DEFAULT '',       -- 结构化失败分类（旧记录为空）
    judgment_json TEXT DEFAULT '{}',    -- 独立语义/视觉裁决与引用事实
    oracle_json TEXT DEFAULT '{}',      -- 基准环境自身完成信号（若页面提供）
    FOREIGN KEY(test_case_id) REFERENCES test_cases(id)
);

CREATE TABLE IF NOT EXISTS test_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    test_case_ids TEXT NOT NULL,          -- JSON 数组，如 "[12, 34, 56]"
    concurrency INTEGER DEFAULT 1,        -- 并行度（用户自定，>5 仅提示不强制）
    run_configs_json TEXT DEFAULT '{}',   -- 逐用例执行配置覆盖 {"tc_id": {"timeout":300, "max_steps":30}}
    status TEXT DEFAULT 'running',        -- running / passed / partial / cancelled
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,
    FOREIGN KEY(project_id) REFERENCES projects(id)
);

CREATE TABLE IF NOT EXISTS run_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,               -- 步骤序号
    action TEXT,
    element_id INTEGER,
    target_element_id INTEGER,          -- drag 的目标元素
    observation_id INTEGER,             -- 坐标动作绑定的观察 ID
    action_data_json TEXT DEFAULT '{}', -- 坐标/路径等动作参数
    text TEXT,
    url TEXT,
    status TEXT,                        -- ok / retried / error
    reason TEXT,
    screenshot_path TEXT,
    state_json TEXT DEFAULT '',         -- 该步语义状态：{state_summary, plan_progress, verdict}
    FOREIGN KEY(run_id) REFERENCES runs(id)
);

CREATE TABLE IF NOT EXISTS model_settings (
    kind TEXT PRIMARY KEY,              -- agent / vision
    enabled INTEGER NOT NULL DEFAULT 1,
    model_name TEXT NOT NULL DEFAULT '',
    base_url TEXT NOT NULL DEFAULT '',
    api_key TEXT NOT NULL DEFAULT '',
    protocol TEXT NOT NULL DEFAULT 'openai',  -- openai(兼容) / anthropic(类接口)
    connection_status TEXT NOT NULL DEFAULT 'untested',
    last_error TEXT NOT NULL DEFAULT '',
    last_tested_at TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS run_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    original_status TEXT NOT NULL DEFAULT 'review',
    verdict TEXT NOT NULL,              -- passed / failed
    note TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);

"""


def get_db_connection() -> sqlite3.Connection:
    """创建 SQLite 连接（Row 工厂 + 30s 超时）。"""
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """建表 + 执行增量 migration（幂等）。"""
    with _write_lock:
        with closing(get_db_connection()) as conn:
            conn.executescript(SCHEMA_SQL)
            # migration：老库 projects 补 base_url 列（PRD §12 C 项：任意被测网站）
            cols = [r[1] for r in conn.execute("PRAGMA table_info(projects)")]
            if "base_url" not in cols:
                conn.execute(
                    "ALTER TABLE projects ADD COLUMN base_url TEXT DEFAULT 'http://localhost:8000'"
                )
            if "description" not in cols:
                conn.execute("ALTER TABLE projects ADD COLUMN description TEXT DEFAULT ''")
            if "archived_at" not in cols:
                conn.execute("ALTER TABLE projects ADD COLUMN archived_at TEXT")
            # migration：老库 run_steps 补 state_json 列（每步语义状态）
            step_cols = [r[1] for r in conn.execute("PRAGMA table_info(run_steps)")]
            if "state_json" not in step_cols:
                conn.execute("ALTER TABLE run_steps ADD COLUMN state_json TEXT DEFAULT ''")
            if "target_element_id" not in step_cols:
                conn.execute("ALTER TABLE run_steps ADD COLUMN target_element_id INTEGER")
            if "observation_id" not in step_cols:
                conn.execute("ALTER TABLE run_steps ADD COLUMN observation_id INTEGER")
            if "action_data_json" not in step_cols:
                conn.execute("ALTER TABLE run_steps ADD COLUMN action_data_json TEXT DEFAULT '{}'")
            # migration：runs 补 batch_id 列（批次功能）
            run_cols = [r[1] for r in conn.execute("PRAGMA table_info(runs)")]
            if "batch_id" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN batch_id INTEGER")
            if "tc_snapshot_json" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN tc_snapshot_json TEXT")
            if "phase" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN phase TEXT DEFAULT 'queued'")
                conn.execute(
                    "UPDATE runs SET phase = CASE WHEN status = 'running' THEN 'observing' "
                    "ELSE 'completed' END"
                )
            if "created_at" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN created_at TEXT")
                conn.execute("UPDATE runs SET created_at = COALESCE(started_at, CURRENT_TIMESTAMP)")
            if "failure_code" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN failure_code TEXT DEFAULT ''")
            if "judgment_json" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN judgment_json TEXT DEFAULT '{}'")
            if "oracle_json" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN oracle_json TEXT DEFAULT '{}'")
            # migration：test_cases 补 revision（版本号）
            tc_cols = [r[1] for r in conn.execute("PRAGMA table_info(test_cases)")]
            if "revision" not in tc_cols:
                conn.execute("ALTER TABLE test_cases ADD COLUMN revision INTEGER DEFAULT 1")
            if "archived_at" not in tc_cols:
                conn.execute("ALTER TABLE test_cases ADD COLUMN archived_at TEXT")
            # migration：test_batches 补 run_configs_json（逐用例执行配置覆盖）
            batch_cols = [r[1] for r in conn.execute("PRAGMA table_info(test_batches)")]
            if "run_configs_json" not in batch_cols:
                conn.execute("ALTER TABLE test_batches ADD COLUMN run_configs_json TEXT DEFAULT '{}'")
            # migration：model_settings 补 protocol（openai 兼容 / anthropic 类接口）
            model_cols = [r[1] for r in conn.execute("PRAGMA table_info(model_settings)")]
            if "protocol" not in model_cols:
                conn.execute("ALTER TABLE model_settings ADD COLUMN protocol TEXT NOT NULL DEFAULT 'openai'")
            # 老库可能已有测试用例，但没有对应的 revision 1 记录。补齐当前定义，
            # 让后续编辑与历史快照始终有稳定的版本基线。
            conn.execute(
                "INSERT INTO test_case_revisions "
                "(test_case_id, revision, name, start_url, goal, assertions_json, max_steps, timeout, created_at) "
                "SELECT tc.id, COALESCE(tc.revision, 1), tc.name, tc.start_url, tc.goal, "
                "tc.assertions_json, tc.max_steps, tc.timeout, COALESCE(tc.created_at, CURRENT_TIMESTAMP) "
                "FROM test_cases tc WHERE NOT EXISTS ("
                "SELECT 1 FROM test_case_revisions r WHERE r.test_case_id = tc.id"
                ")"
            )
            # 索引必须在增量列补齐后创建，否则缺少 batch_id 的旧库会在迁移前失败。
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_batch_id ON runs(batch_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_finished_at ON runs(finished_at)")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_test_cases_project_id ON test_cases(project_id)"
            )
            conn.commit()


def write(fn, *args, **kwargs):
    """写操作包装：全局互斥 + 自动提交。"""
    with _write_lock:
        with closing(get_db_connection()) as conn:
            result = fn(conn, *args, **kwargs)
            conn.commit()
            return result


def query(fn, *args, **kwargs):
    """读操作：只读连接。"""
    with closing(get_db_connection()) as conn:
        return fn(conn, *args, **kwargs)
