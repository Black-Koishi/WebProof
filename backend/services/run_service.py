"""旧运行入口的兼容门面。

项目与测试定义、运行任务命令、只读投影和人工复核已经分别迁入
backend.application 与 backend.persistence.sqlite。保留本文件是为了让旧调用、
开发脚本和 HTTP 路由在渐进重构期间继续工作。
"""
from backend.application import catalog, dashboard, reviews, run_tasks
from backend.application.system_capacity import get_system_capacity
from backend.domain.errors import ConflictError, ModelNotConfiguredError, NotFoundError
from backend.persistence.sqlite import run_queries

# 系统与启动恢复
system_capacity = get_system_capacity
recover_interrupted_runs = run_tasks.recover_interrupted

# 项目与测试定义
create_project = catalog.create_project
get_project = catalog.get_project
list_projects = catalog.list_projects
update_project = catalog.update_project
archive_project = catalog.archive_project
restore_project = catalog.restore_project
list_test_cases = catalog.list_test_cases
create_test_case = catalog.create_test_case
get_test_case = catalog.get_test_case
update_test_case = catalog.update_test_case
copy_test_case = catalog.copy_test_case
archive_test_case = catalog.archive_test_case
restore_test_case = catalog.restore_test_case
list_test_case_revisions = catalog.list_test_case_revisions
get_project_overview = catalog.get_project_overview

# 运行任务命令
create_run_task = run_tasks.submit
create_batch = run_tasks.submit_batch
start_run = run_tasks.submit_single
cancel_task = run_tasks.cancel

# 运行任务与测试执行投影
list_run_tasks = run_queries.list_tasks
list_run_tasks_page = run_queries.list_tasks_page
get_run_task = run_queries.get_task
get_run_task_page = run_queries.get_task_page
get_run = run_queries.get_run
list_runs = run_queries.list_runs
list_runs_page = run_queries.list_runs_page
list_batches = run_queries.list_batches
get_batch = run_queries.get_batch

# 复核与统计
review_run = reviews.review_run
get_global_stats = dashboard.get_global_stats
get_dashboard = dashboard.get_dashboard


def cancel_batch(batch_id: int) -> bool:
    from backend.services.batch_executor import cancel_batch as cancel
    return cancel(batch_id)


# 少量旧测试与脚本仍用它构造时间；新代码不应依赖此私有名称。
_now = run_tasks._now

__all__ = [
    "ConflictError", "ModelNotConfiguredError", "NotFoundError",
    "system_capacity", "recover_interrupted_runs",
    "create_project", "get_project", "list_projects", "update_project",
    "archive_project", "restore_project", "list_test_cases", "create_test_case",
    "get_test_case", "update_test_case", "copy_test_case", "archive_test_case",
    "restore_test_case", "list_test_case_revisions", "get_project_overview",
    "create_run_task", "create_batch", "start_run", "cancel_task", "cancel_batch",
    "list_run_tasks", "list_run_tasks_page", "get_run_task", "get_run_task_page",
    "get_run", "list_runs", "list_runs_page", "list_batches", "get_batch",
    "review_run", "get_global_stats", "get_dashboard",
]
