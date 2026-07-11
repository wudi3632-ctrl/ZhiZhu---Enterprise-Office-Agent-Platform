"""定时任务 SQLite 数据库连接与表初始化。

使用 Python 标准库 sqlite3，无需额外安装。
"""
import sqlite3
from pathlib import Path

# 数据库文件路径：放在 agents/data/ 下
# Path(__file__) = .../agents/scheduler/db.py
# .parent = scheduler/
# .parent.parent = agents/
_DB_DIR = Path(__file__).resolve().parent.parent / "data"
_DB_PATH = _DB_DIR / "scheduler.db"


def get_connection() -> sqlite3.Connection:
    """获取 SQLite 连接。

    每次调用返回新连接，用完即关（SQLite 轻量，避免多线程共享连接问题）。
      · check_same_thread=False：允许 FastScheduler 的 worker 线程跨线程访问
      · row_factory=Row：查询结果可用 row['task_id'] 按列名取值（dict 风格）
      · WAL 模式：并发读写更安全（读不阻塞写，写不阻塞读）
    """
    _DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(_DB_PATH),
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    """创建 scheduled_tasks 表（如果不存在）。

    在 app 启动时调一次即可。CREATE TABLE IF NOT EXISTS 是幂等的。
    task_id 用 INTEGER PRIMARY KEY AUTOINCREMENT：自增整数，大模型不需要填。
    """
    conn = get_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scheduled_tasks (
                task_id          INTEGER PRIMARY KEY AUTOINCREMENT,
                task_name        TEXT NOT NULL,
                cron_expression  TEXT NOT NULL,
                scheduler_job_id TEXT NOT NULL DEFAULT '',
                status           TEXT DEFAULT 'active',
                created_at       DATETIME DEFAULT CURRENT_TIMESTAMP,
                last_result      TEXT,
                last_run_at      DATETIME
            )
        """)
        conn.commit()
        print(f"[db] scheduled_tasks 表已就绪 @ {_DB_PATH}", flush=True)
    finally:
        conn.close()


if __name__ == '__main__':
    init_db()
