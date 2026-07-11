"""聊天会话持久化（SQLite）。

把 web/backend/main.py 里原来只存在内存的 sessions 字典落盘，
后端重启后能完整恢复「对话历史 + 多轮上下文(state)」。

state(SupervisorState)含 LangChain Message 对象，用 langchain_core.load.dumps/loads
做可逆序列化（已验证 SystemMessage/HumanMessage/AIMessage + tool_calls 都能往返）；
messages(用户可见的简化记录)是原生 dict 列表，直接 json。

设计：内存 sessions 字典为「缓存」，DB 为「真身」。
  · 启动时 load_all_sessions 把 DB 全量灌入内存 dict；
  · 新建 / 每轮对话结束 / 删除时同步写 DB。
这样 main.py 其余代码仍只读写内存 dict，改动最小。
"""
import json
import sqlite3
from pathlib import Path
from langchain_core.load import dumps as _lc_dumps, loads as _lc_loads

# agents/data/sessions.db（和 scheduler.db 同目录）
# 本文件在 agent-system/web/backend/，向上 3 级到 agent-system
_DB_DIR = Path(__file__).resolve().parent.parent.parent / "agents" / "data"
_DB_PATH = _DB_DIR / "sessions.db"


def _conn() -> sqlite3.Connection:
    _DB_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init_sessions_db():
    """建表（幂等），app 启动时调一次。"""
    _DB_DIR.mkdir(parents=True, exist_ok=True)
    c = _conn()
    try:
        c.execute("""
            CREATE TABLE IF NOT EXISTS chat_sessions (
                session_id    TEXT PRIMARY KEY,
                created_at    TEXT NOT NULL,
                state_json    TEXT NOT NULL,
                messages_json TEXT NOT NULL
            )
        """)
        c.commit()
        print(f"[db] chat_sessions 表已就绪 @ {_DB_PATH}", flush=True)
    finally:
        c.close()


def load_all_sessions() -> dict:
    """启动时把所有会话恢复成与 main.py sessions dict 同构的结构：
    {session_id: {"state": SupervisorState, "created_at": str, "messages": [...]}}。
    单条反序列化失败只跳过该会话，不影响其它。
    """
    out = {}
    c = _conn()
    try:
        rows = c.execute(
            "SELECT session_id, created_at, state_json, messages_json FROM chat_sessions"
        ).fetchall()
    finally:
        c.close()
    for r in rows:
        try:
            state = _lc_loads(r["state_json"])
            messages = json.loads(r["messages_json"])
            out[r["session_id"]] = {
                "state": state,
                "created_at": r["created_at"],
                "messages": messages,
            }
        except Exception as e:
            print(f"[sessions] 会话 {r['session_id']} 反序列化失败，跳过: {e}", flush=True)
    return out


def save_session(session_id: str, created_at: str, state: dict, messages: list):
    """新建 / 更新会话。state 用 dumps 序列化；messages 是原生 dict 列表直接 json。
    序列化或写库失败只打日志，不影响在线对话（最差退化为该会话本次不落盘）。
    """
    try:
        state_json = _lc_dumps(state)
    except Exception as e:
        print(f"[sessions] state 序列化失败（{session_id}），跳过持久化: {e}", flush=True)
        return
    c = _conn()
    try:
        c.execute(
            "INSERT OR REPLACE INTO chat_sessions "
            "(session_id, created_at, state_json, messages_json) VALUES (?, ?, ?, ?)",
            (session_id, created_at, state_json, json.dumps(messages, ensure_ascii=False)),
        )
        c.commit()
    except Exception as e:
        print(f"[sessions] 保存会话 {session_id} 失败: {e}", flush=True)
    finally:
        c.close()


def delete_session(session_id: str):
    c = _conn()
    try:
        c.execute("DELETE FROM chat_sessions WHERE session_id = ?", (session_id,))
        c.commit()
    finally:
        c.close()
