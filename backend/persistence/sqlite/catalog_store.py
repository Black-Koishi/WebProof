"""项目、测试定义和版本历史的 SQLite 持久化。"""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Optional

from backend.persistence.sqlite import database

# ── 序列化辅助 ──────────────────────────────────────

def _loads(value, fallback):
    """容错解析旧记录中的 JSON 字段。

    Args:
        value: 需要校验、转换或保存的值。
        fallback: 缺少有效数据时使用的默认值。

    Returns:
        解析后的 JSON 数据；解析失败时返回给定默认值。
    """
    try:
        return json.loads(value) if value else fallback
    except (TypeError, ValueError):
        return fallback


# ── 项目持久化 ──────────────────────────────────────

def create_project(name: str, description: str, base_url: str, created_at: str) -> int:
    """写入项目并返回主键。

    Args:
        name: 领域对象的显示名称。
        description: 领域对象的补充说明。
        base_url: 项目对应的网站基础地址。
        created_at: 记录创建时间。

    Returns:
        处理得到的整数。
    """
    return database.write(lambda conn: conn.execute(
        "INSERT INTO projects (name,description,base_url,created_at) VALUES (?,?,?,?)",
        (name, description, base_url, created_at),
    ).lastrowid)


def get_project(project_id: int) -> Optional[dict]:
    """按主键读取项目。

    Args:
        project_id: 项目 ID。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    row = database.query(lambda conn: conn.execute(
        "SELECT * FROM projects WHERE id=?", (project_id,)
    ).fetchone())
    return dict(row) if row else None


def list_projects(scope: str) -> list[dict]:
    """以固定次数查询生成全部项目摘要，避免逐项目、逐测试查询。

    Args:
        scope: 查询使用的归档范围。

    Returns:
        处理得到的结构化数据列表。
    """
    def _query(conn):
        """在同一读连接中组装项目、结果和活动统计。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        sql = "SELECT * FROM projects"
        if scope == "active":
            sql += " WHERE archived_at IS NULL"
        elif scope == "archived":
            sql += " WHERE archived_at IS NOT NULL"
        sql += " ORDER BY created_at DESC,id DESC"
        projects = [dict(row) for row in conn.execute(sql).fetchall()]
        if not projects:
            return []

        latest_by_project: dict[int, list[str]] = defaultdict(list)
        for row in conn.execute(
            "SELECT tc.project_id,COALESCE((SELECT r.status FROM runs r "
            "WHERE r.test_case_id=tc.id AND r.status NOT IN ('queued','running','cancelled') "
            "ORDER BY r.id DESC LIMIT 1),'untested') latest_status "
            "FROM test_cases tc WHERE tc.archived_at IS NULL"
        ).fetchall():
            latest_by_project[row["project_id"]].append(row["latest_status"])

        activity = {
            row["project_id"]: dict(row)
            for row in conn.execute(
                "SELECT tc.project_id,MAX(COALESCE(r.finished_at,r.started_at,r.created_at)) latest_run_at,"
                "COUNT(DISTINCT CASE WHEN r.status IN ('queued','running') THEN r.test_case_id END) "
                "running_count FROM test_cases tc LEFT JOIN runs r ON r.test_case_id=tc.id "
                "GROUP BY tc.project_id"
            ).fetchall()
        }
        for project in projects:
            statuses = latest_by_project.get(project["id"], [])
            recent = activity.get(project["id"], {})
            project.update({
                "test_count": len(statuses),
                "passed_count": statuses.count("passed"),
                "failed_count": statuses.count("failed"),
                "review_count": statuses.count("review"),
                "error_count": statuses.count("error"),
                "untested_count": statuses.count("untested"),
                "running_count": recent.get("running_count", 0),
                "latest_run_at": recent.get("latest_run_at"),
            })
        return projects
    return database.query(_query)


def update_project(project_id: int, name: str, description: str, base_url: str) -> None:
    """更新项目的当前可编辑字段。

    Args:
        project_id: 项目 ID。
        name: 领域对象的显示名称。
        description: 领域对象的补充说明。
        base_url: 项目对应的网站基础地址。

    Returns:
        无返回值。
    """
    database.write(lambda conn: conn.execute(
        "UPDATE projects SET name=?,description=?,base_url=? WHERE id=?",
        (name, description, base_url, project_id),
    ))


def has_active_runs(project_id: int, test_case_id: Optional[int] = None) -> bool:
    """检查项目或指定测试是否仍有排队、执行中的记录。

    Args:
        project_id: 项目 ID。
        test_case_id: 测试用例 ID。

    Returns:
        条件成立时返回 `True`，否则返回 `False`。
    """
    def _query(conn):
        """只探测首条活动执行，避免无意义的全量计数。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        sql = (
            "SELECT 1 FROM runs r JOIN test_cases tc ON tc.id=r.test_case_id "
            "WHERE tc.project_id=? AND r.status IN ('queued','running')"
        )
        params: list = [project_id]
        if test_case_id is not None:
            sql += " AND tc.id=?"
            params.append(test_case_id)
        return conn.execute(sql + " LIMIT 1", params).fetchone() is not None
    return database.query(_query)


def set_project_archived(project_id: int, archived_at: Optional[str]) -> None:
    """设置或清除项目归档时间。

    Args:
        project_id: 项目 ID。
        archived_at: 归档时间；为空表示恢复为活动状态。

    Returns:
        无返回值。
    """
    database.write(lambda conn: conn.execute(
        "UPDATE projects SET archived_at=? WHERE id=?", (archived_at, project_id)
    ))


# ── 测试定义与版本 ──────────────────────────────────

def list_test_cases(project_id: Optional[int], scope: str) -> list[dict]:
    """按项目和归档范围读取测试定义摘要。

    Args:
        project_id: 项目 ID。
        scope: 查询使用的归档范围。

    Returns:
        处理得到的结构化数据列表。
    """
    def _query(conn):
        """动态拼装可选过滤条件并执行列表查询。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        sql = (
            "SELECT tc.id,tc.project_id,tc.name,tc.start_url,tc.goal,tc.max_steps,"
            "tc.timeout,tc.revision,tc.archived_at,p.name AS project_name,p.base_url "
            "FROM test_cases tc JOIN projects p ON p.id=tc.project_id"
        )
        conditions: list[str] = []
        params: list = []
        if project_id is not None:
            conditions.append("tc.project_id=?")
            params.append(project_id)
        if scope == "active":
            conditions.append("tc.archived_at IS NULL")
        elif scope == "archived":
            conditions.append("tc.archived_at IS NOT NULL")
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        return [dict(row) for row in conn.execute(sql + " ORDER BY tc.id", params).fetchall()]
    return database.query(_query)


def create_test_case(record: dict, created_at: str) -> int:
    """在一个事务内写入测试定义及其第一个版本。

    Args:
        record: 当前要转换或保存的结构化记录。
        created_at: 记录创建时间。

    Returns:
        处理得到的整数。
    """
    def _write(conn):
        """共享事务，避免定义成功但版本记录缺失。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        assertions_json = json.dumps(record["assertions"], ensure_ascii=False)
        row = conn.execute(
            "INSERT INTO test_cases (project_id,name,start_url,goal,assertions_json,max_steps,"
            "timeout,revision,created_at) VALUES (?,?,?,?,?,?,?,1,?)",
            (
                record["project_id"], record["name"], record["start_url"], record["goal"],
                assertions_json, record["max_steps"], record["timeout"], created_at,
            ),
        )
        test_case_id = row.lastrowid
        conn.execute(
            "INSERT INTO test_case_revisions (test_case_id,revision,name,start_url,goal,"
            "assertions_json,max_steps,timeout,created_at) VALUES (?,1,?,?,?,?,?,?,?)",
            (
                test_case_id, record["name"], record["start_url"], record["goal"],
                assertions_json, record["max_steps"], record["timeout"], created_at,
            ),
        )
        return test_case_id
    return database.write(_write)


def get_test_case(test_case_id: int) -> Optional[dict]:
    """读取测试定义，并解析校验规则与项目上下文。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    def _query(conn):
        """关联项目后还原对应用例所需的字典结构。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        row = conn.execute(
            "SELECT tc.*,p.base_url,p.name AS project_name,"
            "p.archived_at AS project_archived_at FROM test_cases tc "
            "JOIN projects p ON p.id=tc.project_id WHERE tc.id=?",
            (test_case_id,),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["assertions"] = _loads(item.pop("assertions_json"), [])
        return item
    return database.query(_query)


def update_test_case(test_case_id: int, record: dict, updated_at: str) -> None:
    """在一个事务内更新测试并追加版本快照。

    Args:
        test_case_id: 测试用例 ID。
        record: 当前要转换或保存的结构化记录。
        updated_at: 记录更新时间。

    Returns:
        无返回值。
    """
    def _write(conn):
        """保证当前版本号和历史版本记录同步增长。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        assertions_json = json.dumps(record["assertions"], ensure_ascii=False)
        conn.execute(
            "UPDATE test_cases SET name=?,start_url=?,goal=?,assertions_json=?,max_steps=?,"
            "timeout=?,revision=revision+1 WHERE id=?",
            (
                record["name"], record["start_url"], record["goal"], assertions_json,
                record["max_steps"], record["timeout"], test_case_id,
            ),
        )
        revision = conn.execute(
            "SELECT revision FROM test_cases WHERE id=?", (test_case_id,)
        ).fetchone()["revision"]
        conn.execute(
            "INSERT INTO test_case_revisions (test_case_id,revision,name,start_url,goal,"
            "assertions_json,max_steps,timeout,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                test_case_id, revision, record["name"], record["start_url"], record["goal"],
                assertions_json, record["max_steps"], record["timeout"], updated_at,
            ),
        )
    database.write(_write)


def set_test_case_archived(test_case_id: int, archived_at: Optional[str]) -> None:
    """设置或清除测试用例归档时间。

    Args:
        test_case_id: 测试用例 ID。
        archived_at: 归档时间；为空表示恢复为活动状态。

    Returns:
        无返回值。
    """
    database.write(lambda conn: conn.execute(
        "UPDATE test_cases SET archived_at=? WHERE id=?", (archived_at, test_case_id)
    ))


def list_revisions(test_case_id: int) -> list[dict]:
    """按版本倒序返回测试用例历史。

    Args:
        test_case_id: 测试用例 ID。

    Returns:
        处理得到的结构化数据列表。
    """
    def _query(conn):
        """读取并解析所有版本中的确定性校验 JSON。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        result = []
        for row in conn.execute(
            "SELECT id,revision,name,start_url,goal,assertions_json,max_steps,timeout,created_at "
            "FROM test_case_revisions WHERE test_case_id=? ORDER BY revision DESC",
            (test_case_id,),
        ).fetchall():
            item = dict(row)
            item["assertions"] = _loads(item.pop("assertions_json"), [])
            result.append(item)
        return result
    return database.query(_query)


def project_overview(project_id: int, test_scope: str) -> Optional[dict]:
    """生成项目详情页使用的测试与最近结果投影。

    Args:
        project_id: 项目 ID。
        test_scope: 测试用例的归档范围。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    project = get_project(project_id)
    if project is None:
        return None

    def _query(conn):
        """在一次查询中读取测试及其最近执行摘要。

        Args:
            conn: 当前 SQLite 数据库连接。

        Returns:
            供外层持久化操作继续处理的查询或写入结果。
        """
        condition = "tc.archived_at IS NULL" if test_scope == "active" else "tc.archived_at IS NOT NULL"
        rows = conn.execute(
            "SELECT tc.id,tc.name,tc.start_url,tc.goal,tc.timeout,tc.max_steps,tc.revision,"
            "tc.archived_at,tc.assertions_json,"
            "(SELECT status FROM runs WHERE test_case_id=tc.id ORDER BY id DESC LIMIT 1) latest_status,"
            "(SELECT id FROM runs WHERE test_case_id=tc.id ORDER BY id DESC LIMIT 1) latest_run_id,"
            "(SELECT started_at FROM runs WHERE test_case_id=tc.id ORDER BY id DESC LIMIT 1) latest_run_started_at,"
            "(SELECT COALESCE(finished_at,started_at,created_at) FROM runs WHERE test_case_id=tc.id "
            "ORDER BY id DESC LIMIT 1) latest_run_at "
            f"FROM test_cases tc WHERE tc.project_id=? AND {condition} ORDER BY tc.id",
            (project_id,),
        ).fetchall()
        tests = []
        for row in rows:
            test = dict(row)
            test["assertions"] = _loads(test.pop("assertions_json"), [])
            tests.append(test)
        statuses = [test["latest_status"] for test in tests]
        return {
            **project,
            "test_cases": tests,
            "runs_total": len(tests),
            "runs_passed": statuses.count("passed"),
            "runs_failed": statuses.count("failed"),
            "runs_review": statuses.count("review"),
            "runs_error": statuses.count("error"),
            "latest_run_at": max((test["latest_run_at"] or "" for test in tests), default="") or None,
        }
    return database.query(_query)
