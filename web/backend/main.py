"""
FastAPI 后端服务 - 多Agent系统
支持SSE流式通信、WebSocket、Agent状态实时推送
"""
import os
import sys
import json
import asyncio
import uuid
import time
import threading
from typing import AsyncGenerator, Dict, Any, Optional, List
from datetime import datetime
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sse_starlette.sse import EventSourceResponse
from pydantic import BaseModel
from pathlib import Path

# 添加agent路径
# 当前文件: f:\research\Agent Project\agent-system\web\backend\main.py
# 需要: f:\research\Agent Project\agent-system\ 在 sys.path 中
BACKEND_DIR = Path(__file__).parent.absolute()  # agent-system\web\backend
WEB_DIR = BACKEND_DIR.parent                   # agent-system\web
AGENT_SYSTEM_DIR = WEB_DIR.parent              # agent-system
AGENTS_DIR = AGENT_SYSTEM_DIR / 'agents'       # agent-system\agents
sys.path.insert(0, str(AGENT_SYSTEM_DIR))
sys.path.insert(0, str(AGENTS_DIR))
sys.path.insert(0, str(BACKEND_DIR))  # 让本目录的 sessions_store 等模块可被 import
from agents.Supervisor_Agent import create_initial_state, supervisor_graph

# 数据模型
class Attachment(BaseModel):
    filename: str
    path: str
    size: Optional[int] = None


class ChatMessage(BaseModel):
    message: str
    session_id: Optional[str] = None
    attachments: Optional[List[Attachment]] = None


class StreamEvent(BaseModel):
    type: str  # 'thought', 'agent_switch', 'task_update', 'final', 'error'
    data: Dict[str, Any]
    timestamp: str


# 应用初始化
app = FastAPI(
    title="Multi-Agent System API",
    description="企业级多Agent协作系统后端服务",
    version="1.0.0"
)

# CORS配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 生产环境应限制具体域名
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# 会话存储
sessions: Dict[str, Dict[str, Any]] = {}


# ────────────────────────────────────────────────────────────
# 附件临时存储 + 自动清理
# ────────────────────────────────────────────────────────────
UPLOAD_DIR = BACKEND_DIR / 'uploads'
UPLOAD_DIR.mkdir(exist_ok=True)

# 文件保留时长：1 小时（足够完成一轮多 agent 任务）
FILE_TTL_SECONDS = 3600
# 清理扫描间隔：10 分钟
CLEANUP_INTERVAL_SECONDS = 600

def _cleanup_uploads_loop():
    """后台线程：周期性扫描 uploads/ 目录，删除超过 TTL 的文件。"""
    while True:
        try:
            now = time.time()
            for f in UPLOAD_DIR.iterdir():
                if not f.is_file():
                    continue
                try:
                    mtime = f.stat().st_mtime
                except OSError:
                    continue
                if now - mtime > FILE_TTL_SECONDS:
                    try:
                        f.unlink()
                        print(f"[cleanup] 删除过期上传文件: {f.name}", flush=True)
                    except OSError:
                        pass
        except Exception as e:
            print(f"[cleanup] 扫描异常: {e}", flush=True)
        time.sleep(CLEANUP_INTERVAL_SECONDS)


# 守护线程：随主进程退出
threading.Thread(target=_cleanup_uploads_loop, daemon=True).start()


# ────────────────────────────────────────────────────────────
# 定时任务 SQLite 表初始化（FastScheduler 的 scheduled_tasks 表）
# 必须在 any endpoint 访问 scheduled_tasks 之前调一次
# 注：AGENTS_DIR 已在文件顶部加到 sys.path，这里直接 import 即可
# ────────────────────────────────────────────────────────────
try:
    from scheduler.db import init_db as _init_scheduler_db
    _init_scheduler_db()
except Exception as _e:
    print(f"[startup] scheduled_tasks 表初始化失败（不影响其他功能）: {_e}", flush=True)

# 聊天会话持久化：把内存 sessions 字典落盘到 SQLite，后端重启后能恢复
# 完整的对话历史 + 多轮上下文(state)。启动时把 DB 全量灌入内存 dict。
try:
    from sessions_store import (
        init_sessions_db as _init_sessions_db,
        load_all_sessions as _load_all_sessions,
    )
    _init_sessions_db()
    sessions.update(_load_all_sessions())
    print(f"[startup] 已从 DB 恢复 {len(sessions)} 个聊天会话", flush=True)
except Exception as _e:
    print(f"[startup] 聊天会话持久化初始化失败（退回纯内存模式）: {_e}", flush=True)


# WebSocket连接管理器
class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}

    async def connect(self, session_id: str, websocket: WebSocket):
        await websocket.accept()
        self.active_connections[session_id] = websocket

    def disconnect(self, session_id: str):
        if session_id in self.active_connections:
            del self.active_connections[session_id]

    async def send_personal(self, session_id: str, message: dict):
        if session_id in self.active_connections:
            await self.active_connections[session_id].send_json(message)

    async def broadcast(self, message: dict):
        for connection in self.active_connections.values():
            await connection.send_json(message)


manager = ConnectionManager()


def get_or_create_session(session_id: Optional[str]) -> str:
    """获取或创建会话"""
    if session_id and session_id in sessions:
        return session_id
    new_session_id = str(uuid.uuid4())
    sessions[new_session_id] = {
        "state": create_initial_state(),
        "created_at": datetime.now().isoformat(),
        "messages": []
    }
    # 持久化新会话（初始 state），重启后可恢复
    try:
        from sessions_store import save_session as _save_session
        _save_session(
            new_session_id,
            sessions[new_session_id]["created_at"],
            sessions[new_session_id]["state"],
            sessions[new_session_id]["messages"],
        )
    except Exception as _e:
        print(f"[session] 新会话持久化失败（不影响对话）: {_e}", flush=True)
    return new_session_id


async def stream_agent_events(
    user_message: str,
    session_id: str,
    attachments: Optional[List[Attachment]] = None,
) -> AsyncGenerator[Dict[str, Any], None]:
    """流式生成Agent执行事件"""
    state = sessions[session_id]["state"]

    try:
        # 发送思考开始事件
        yield {
            "type": "thought_start",
            "data": {
                "message": "正在分析您的需求...",
                "agent": "supervisor"
            },
            "timestamp": datetime.now().isoformat()
        }

        # 解锁任务规划
        state['plan_locked'] = False

        # 添加用户消息
        # 若有附件：把文件路径拼到用户问题前，让 supervisor / Tool_Agent 能读到文件内容
        # ⚠️ 格式必须和 agents/define/define_state.py 里 extract_file_paths_from_state 对齐：
        #    - header 必须以「[用户上传了文件」开头（不能写成「以下文件」）
        #    - 文件行格式：`- 原始文件名：绝对路径`（用全角冒号「：」分隔，是 extractor 的关键标识）
        # 否则 Tool_Agent 提取不到完整路径，会退化为只用 basename 调 read_file，
        # 路径相对于 CWD 解析导致 FileNotFoundError。
        from langchain_core.messages import HumanMessage
        effective_message = user_message
        if attachments:
            file_lines = []
            for att in attachments:
                # 全角冒号是 extractor 的关键标识，不要改成半角
                file_lines.append(f"- {att.filename}：{att.path}")
            files_block = (
                "[用户上传了文件，已保存到本地临时目录]\n"
                "调用 read_file 时必须使用下列完整路径（含盘符/目录/uuid前缀_文件名），"
                "不要只用文件名。\n"
                + "\n".join(file_lines)
                + "\n\n"
            )
            effective_message = files_block + user_message

        state['messages'].append(HumanMessage(content=effective_message))

        # 流式执行 graph：用 stream_mode='updates' 拿到 {节点名: 输出} 形式的事件
        # 默认 'values' 返回完整 state 快照，与下面解析逻辑不匹配
        # 同时累积 node_output 到本地 state，让最终回复提取能找到子 agent 的 AIMessage
        emitted_task_ids: set = set()  # 已发送过 task_progress / task_complete 的稳定 ID
        # 记录上一轮 finished_tasks，用来识别「新增已完成」并按稳定 ID 补发 task_complete
        prev_finished_labels: set = set(
            _clean_task_label(t) for t in state.get('finished_tasks', [])
        )

        async for event in supervisor_graph.astream(state, stream_mode='updates'):
            for node_name, node_output in event.items():
                if not isinstance(node_output, dict):
                    continue

                # —— 累积 state,让最终回复能找到子 agent 输出 ——
                if 'messages' in node_output:
                    new_msgs = node_output.get('messages') or []
                    # 过滤掉 RemoveMessage（仅保留实际增加的消息）
                    for m in new_msgs:
                        if getattr(m, '__class__.__name__', '') == 'RemoveMessage':
                            continue
                        state['messages'].append(m)
                if 'next_agent' in node_output:
                    state['next_agent'] = node_output['next_agent']
                if 'tasks' in node_output:
                    state['tasks'] = node_output.get('tasks', [])
                if 'finished_tasks' in node_output:
                    state['finished_tasks'] = node_output.get('finished_tasks', [])
                if 'plan_locked' in node_output:
                    state['plan_locked'] = node_output['plan_locked']

                # —— 节点切换事件（不暴露子 agent 真名，前端只用做活跃指示）——
                next_agent = node_output.get('next_agent')
                if next_agent and next_agent != 'END':
                    yield {
                        "type": "agent_switch",
                        "data": {
                            "from": "supervisor",
                            "to": "worker",
                            "agent_display": "正在处理"
                        },
                        "timestamp": datetime.now().isoformat()
                    }

                # —— 任务进度：用「清洗后的任务文本」作为稳定 ID，避免重复 ——
                if 'tasks' in node_output or 'finished_tasks' in node_output:
                    tasks = state.get('tasks', [])
                    finished_tasks = state.get('finished_tasks', [])

                    # 进行中：tasks 里带 [→] 的
                    for task in tasks:
                        if '[→]' in task:
                            label = _clean_task_label(task)
                            tid = label
                            if tid not in emitted_task_ids:
                                emitted_task_ids.add(tid)
                                yield {
                                    "type": "task_progress",
                                    "data": {
                                        "task": label,
                                        "status": "in_progress",
                                        "id": tid,
                                    },
                                    "timestamp": datetime.now().isoformat()
                                }

                    # 已完成：finished_tasks 里相对上一轮新增的
                    for task in finished_tasks:
                        label = _clean_task_label(task)
                        if label in prev_finished_labels:
                            continue
                        prev_finished_labels.add(label)
                        # 若此前以 in_progress 发过,这里走 upsert 更新为 completed（同一 ID）
                        # 若没发过（直接跳到完成），也补一条 completed
                        yield {
                            "type": "task_complete",
                            "data": {
                                "task": label,
                                "status": "completed",
                                "id": label,
                            },
                            "timestamp": datetime.now().isoformat()
                        }
                        emitted_task_ids.add(label)

                # —— 思考内容（仅 supervisor 节点的最终回复性 AIMessage）——
                if node_name == 'supervisor' and 'messages' in node_output:
                    messages = node_output['messages']
                    if messages:
                        last_msg = messages[-1]
                        if hasattr(last_msg, 'content'):
                            content = (last_msg.content or '').strip()
                            # 跳过路由 JSON 与空内容
                            if content and not content.startswith('{'):
                                preview = content[:200] + ('...' if len(content) > 200 else '')
                                yield {
                                    "type": "thought_content",
                                    "data": {
                                        "content": preview,
                                        "agent": "supervisor"
                                    },
                                    "timestamp": datetime.now().isoformat()
                                }

        # 最终回复：从累积后的 state 中提取，然后分块流式 emit
        # LangGraph 的 astream 是节点级 diff，不到 LLM token 级，
        # 这里把完整 final_text 切片后逐块 yield，让前端实现打字机效果
        final_text = _extract_final_text(state)
        CHUNK_SIZE = 6         # 每块 6 字符（兼顾中英文：1 汉字算 1 字符）
        CHUNK_DELAY = 0.018    # 块间 18ms，整体 ~ 500 字符 / 1.5 秒
        for i in range(0, len(final_text), CHUNK_SIZE):
            chunk = final_text[i:i + CHUNK_SIZE]
            yield {
                "type": "final_chunk",
                "data": {"content": chunk},
                "timestamp": datetime.now().isoformat()
            }
            await asyncio.sleep(CHUNK_DELAY)

        # final 事件作为"流结束"信号；content 为完整文本，前端会再 set 一次（幂等）
        yield {
            "type": "final",
            "data": {
                "content": final_text,
                "agent": "supervisor"
            },
            "timestamp": datetime.now().isoformat()
        }

        # 更新session状态
        sessions[session_id]["state"] = state
        sessions[session_id]["messages"].append({
            "role": "user",
            "content": user_message,
            "timestamp": datetime.now().isoformat()
        })
        sessions[session_id]["messages"].append({
            "role": "assistant",
            "content": final_text,
            "timestamp": datetime.now().isoformat()
        })

        # 持久化更新（state + 历史消息），重启后能恢复完整上下文
        try:
            from sessions_store import save_session as _save_session
            _save_session(
                session_id,
                sessions[session_id]["created_at"],
                sessions[session_id]["state"],
                sessions[session_id]["messages"],
            )
        except Exception as _e:
            print(f"[session] 会话更新持久化失败（不影响对话）: {_e}", flush=True)

    except Exception as e:
        yield {
            "type": "error",
            "data": {
                "error": str(e),
                "message": "处理过程中出现错误"
            },
            "timestamp": datetime.now().isoformat()
        }


def _extract_final_text(state: Dict[str, Any]) -> str:
    """从state中提取最终回复文本"""
    from langchain_core.messages import AIMessage

    for msg in reversed(state.get('messages', [])):
        if msg.__class__.__name__ != 'AIMessage':
            continue
        if getattr(msg, 'tool_calls', None):
            continue
        content = (getattr(msg, 'content', '') or '').strip()
        if not content:
            continue
        if content.startswith('{') and 'next_agent' in content:
            continue
        return content
    return ""


def _clean_task_label(task: str) -> str:
    """清理任务标签，去掉状态标记和agent前缀"""
    import re

    # 去掉状态标记
    clean = re.sub(r'\s*\[[√→ ]\]\s*', '', task).strip()

    # 去掉agent前缀
    for name in ['HR_Email_Agent', 'Week_Report_Agent', 'Knowledge_Base_Agent', 'Tool_Agent']:
        if clean.startswith(name):
            clean = clean[len(name):]
            break

    # 去掉残留分隔符
    clean = re.sub(r'^[\s:：\-—、,，。\.]+', '', clean).strip()

    return clean or task


# API端点
@app.get("/")
async def root():
    """API根端点"""
    return {
        "service": "Multi-Agent System API",
        "version": "1.0.0",
        "status": "running",
        "endpoints": {
            "chat_sse": "/api/chat/stream - SSE流式对话",
            "chat_ws": "/api/chat/ws - WebSocket对话",
            "sessions": "/api/sessions - 会话管理",
            "health": "/health - 健康检查"
        }
    }


@app.get("/health")
async def health():
    """健康检查"""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "active_sessions": len(sessions),
        "active_websockets": len(manager.active_connections)
    }


@app.post("/api/chat/stream")
async def chat_stream(message: ChatMessage):
    """SSE流式对话端点"""
    session_id = get_or_create_session(message.session_id)

    async def event_generator():
        try:
            async for event in stream_agent_events(
                message.message, session_id, message.attachments
            ):
                yield json.dumps(event, ensure_ascii=False)
        except Exception as e:
            error_event = {
                "type": "error",
                "data": {"error": str(e)},
                "timestamp": datetime.now().isoformat()
            }
            yield json.dumps(error_event, ensure_ascii=False)

    return EventSourceResponse(
        event_generator(),
        media_type="text/event-stream"
    )


# ────────────────────────────────────────────────────────────
# 文件上传：保存到 uploads/ 临时目录，返回路径供前端拼到提问里
# 后台清理线程会按 TTL 自动删除（默认 1 小时）
# ────────────────────────────────────────────────────────────
@app.post("/api/upload")
async def upload_files(files: List[UploadFile] = File(...)):
    if not files:
        raise HTTPException(status_code=400, detail="未提供文件")
    results = []
    for f in files:
        # 用 uuid 前缀避免重名覆盖；保留原始扩展名（Tool_Agent 读文件可能依赖扩展名）
        original_name = f.filename or "file"
        safe_name = f"{uuid.uuid4().hex[:8]}_{original_name}"
        # 防止路径穿越：只取 basename
        safe_name = Path(safe_name).name
        target = UPLOAD_DIR / safe_name
        size = 0
        try:
            with open(target, "wb") as out:
                while True:
                    chunk = await f.read(1024 * 1024)  # 1MB 一片
                    if not chunk:
                        break
                    out.write(chunk)
                    size += len(chunk)
        except OSError as e:
            raise HTTPException(status_code=500, detail=f"保存文件失败: {e}")
        finally:
            await f.close()
        results.append({
            "filename": original_name,
            "path": str(target.absolute()),
            "size": size,
        })
    return {"files": results}


@app.websocket("/api/chat/ws")
async def websocket_chat(websocket: WebSocket):
    """WebSocket对话端点"""
    session_id = str(uuid.uuid4())
    await manager.connect(session_id, websocket)

    try:
        while True:
            data = await websocket.receive_json()
            message_type = data.get("type", "chat")

            if message_type == "chat":
                user_message = data.get("message", "")

                async for event in stream_agent_events(user_message, session_id):
                    await manager.send_personal(session_id, event)

            elif message_type == "ping":
                await manager.send_personal(session_id, {"type": "pong"})

    except WebSocketDisconnect:
        manager.disconnect(session_id)
    except Exception as e:
        await manager.send_personal(session_id, {
            "type": "error",
            "data": {"error": str(e)}
        })
        manager.disconnect(session_id)


@app.get("/api/sessions")
async def get_sessions():
    """获取所有会话列表"""
    return {
        "sessions": [
            {
                "session_id": sid,
                "created_at": s["created_at"],
                "message_count": len(s.get("messages", []))
            }
            for sid, s in sessions.items()
        ]
    }


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: str):
    """获取指定会话详情"""
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = sessions[session_id]
    return {
        "session_id": session_id,
        "created_at": session["created_at"],
        "messages": session.get("messages", []),
        "state": {
            "tasks": session["state"].get("tasks", []),
            "finished_tasks": session["state"].get("finished_tasks", []),
            "next_agent": session["state"].get("next_agent", "")
        }
    }


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    """删除指定会话"""
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    del sessions[session_id]
    # 同步删除持久化记录
    try:
        from sessions_store import delete_session as _delete_session_db
        _delete_session_db(session_id)
    except Exception as _e:
        print(f"[session] 删除持久化记录失败: {_e}", flush=True)
    return {"message": "Session deleted"}


# ────────────────────────────────────────────────────────────
# 定时任务管理（前端独立 HTTP 接口）
# 数据存 agents/data/scheduler.db，和 Tool_Agent 的 LLM 工具共享同一张表
# ────────────────────────────────────────────────────────────
from scheduler.db import get_connection as _get_scheduler_conn
# 复用 ToolAgent_tools 里已经初始化好的 FastScheduler 单例，
# 否则 cancel/pause 不会作用于真正在跑 job 的那个实例
try:
    from tools.ToolAgent_tools import scheduler as _fs_scheduler
except Exception as _e:
    print(f"[startup] FastScheduler 单例导入失败，pause/resume/cancel 将仅改 DB: {_e}", flush=True)
    _fs_scheduler = None


def _row_to_task(row) -> Dict[str, Any]:
    """sqlite3.Row → 可 JSON 序列化的 dict

    时间字段处理：SQLite 的 CURRENT_TIMESTAMP 返回 UTC 时间但**不带时区标记**，
    格式是 'YYYY-MM-DD HH:MM:SS'。前端 JS new Date() 会把它当**本地时间**解析，
    导致北京时间（UTC+8）下显示"创建于 8 小时前"。
    修复：补成 ISO 8601 UTC 格式（带 'T' 分隔符和 'Z' 后缀），让浏览器自动转本地时区。
    """
    return {
        "task_id": row["task_id"],
        "task_name": row["task_name"],
        "cron_expression": row["cron_expression"],
        "status": row["status"],
        "created_at": _sqlite_dt_to_iso_utc(row["created_at"]),
        "last_run_at": _sqlite_dt_to_iso_utc(row["last_run_at"]) if row["last_run_at"] else None,
        "last_result": row["last_result"],
    }


def _sqlite_dt_to_iso_utc(val) -> str:
    """SQLite 'YYYY-MM-DD HH:MM:SS' (UTC naive) → ISO 8601 'YYYY-MM-DDTHH:MM:SSZ'

    已是 ISO 格式（含 T 或 Z）的不重复处理。
    """
    if not val:
        return ""
    s = str(val)
    if 'T' in s or s.endswith('Z'):
        return s
    # 'YYYY-MM-DD HH:MM:SS' → 'YYYY-MM-DDTHH:MM:SSZ'
    return s.replace(' ', 'T', 1) + 'Z'


@app.get("/api/scheduled-tasks")
async def list_scheduled_tasks():
    """列出所有未删除任务（按 created_at 倒序）"""
    conn = _get_scheduler_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM scheduled_tasks WHERE status != 'deleted' ORDER BY created_at DESC"
        ).fetchall()
    finally:
        conn.close()
    return {"tasks": [_row_to_task(r) for r in rows]}


@app.get("/api/scheduled-tasks/{task_id}")
async def get_scheduled_task(task_id: int):
    """单任务详情（完整 last_result）"""
    conn = _get_scheduler_conn()
    try:
        row = conn.execute(
            "SELECT * FROM scheduled_tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Task not found")
    return _row_to_task(row)


@app.post("/api/scheduled-tasks/{task_id}/pause")
async def pause_scheduled_task(task_id: int):
    """暂停任务：DB status=paused + FastScheduler.pause_job"""
    conn = _get_scheduler_conn()
    try:
        row = conn.execute(
            "SELECT scheduler_job_id, status FROM scheduled_tasks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task not found")
        if _fs_scheduler and row["scheduler_job_id"]:
            try:
                _fs_scheduler.pause_job(job_id=row["scheduler_job_id"])
            except Exception as e:
                print(f"[pause] FastScheduler.pause_job 失败（继续改 DB）: {e}", flush=True)
        conn.execute(
            "UPDATE scheduled_tasks SET status = 'paused' WHERE task_id = ?", (task_id,)
        )
        conn.commit()
    finally:
        conn.close()
    return {"message": "paused", "task_id": task_id}


@app.post("/api/scheduled-tasks/{task_id}/resume")
async def resume_scheduled_task(task_id: int):
    """恢复任务：DB status=active + FastScheduler.resume_job"""
    conn = _get_scheduler_conn()
    try:
        row = conn.execute(
            "SELECT scheduler_job_id, status FROM scheduled_tasks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task not found")
        if row["status"] != "paused":
            raise HTTPException(status_code=400, detail=f"当前状态 {row['status']}，无需恢复")
        if _fs_scheduler and row["scheduler_job_id"]:
            try:
                _fs_scheduler.resume_job(job_id=row["scheduler_job_id"])
            except Exception as e:
                print(f"[resume] FastScheduler.resume_job 失败（继续改 DB）: {e}", flush=True)
        conn.execute(
            "UPDATE scheduled_tasks SET status = 'active' WHERE task_id = ?", (task_id,)
        )
        conn.commit()
    finally:
        conn.close()
    return {"message": "resumed", "task_id": task_id}


@app.delete("/api/scheduled-tasks/{task_id}")
async def delete_scheduled_task(task_id: int):
    """软删除：DB status=deleted + FastScheduler.cancel_job"""
    conn = _get_scheduler_conn()
    try:
        row = conn.execute(
            "SELECT scheduler_job_id FROM scheduled_tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task not found")
        if _fs_scheduler and row["scheduler_job_id"]:
            try:
                _fs_scheduler.cancel_job(job_id=row["scheduler_job_id"])
            except Exception as e:
                print(f"[delete] FastScheduler.cancel_job 失败（继续改 DB）: {e}", flush=True)
        conn.execute(
            "UPDATE scheduled_tasks SET status = 'deleted' WHERE task_id = ?", (task_id,)
        )
        conn.commit()
    finally:
        conn.close()
    return {"message": "deleted", "task_id": task_id}


@app.post("/api/scheduled-tasks/{task_id}/run")
async def run_scheduled_task_now(task_id: int):
    """手动触发一次执行：不等 cron，立即跑一次 _execute_tasks

    并发风险：若 cron 刚好此刻也触发，可能并发跑两次。
    短期内可接受（都是只读+写 last_result），不加分布式锁。
    """
    conn = _get_scheduler_conn()
    try:
        row = conn.execute(
            "SELECT task_name FROM scheduled_tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Task not found")

    # 延迟导入打破循环依赖（ToolAgent_tools → Supervisor_Agent → ToolAgent）
    try:
        from tools.ToolAgent_tools import _execute_tasks
        # 后台跑，立即返回；前端稍后刷新看 last_result
        asyncio.create_task(_execute_tasks(task_id, row["task_name"]))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"触发失败: {e}")

    return {"message": "triggered", "task_id": task_id}


# ────────────────────────────────────────────────────────────
# 启动 FastScheduler：之前只创建了 scheduler 单例却从未 start()，
# 后台 worker 线程没跑（fastscheduler_state.json 里 scheduler_running=false），
# 所以 cron 到点也不会执行。这里在 app 启动时把 DB 里的 active/paused 任务
# 重新注册进当前实例并 start()。
# （fastscheduler 重启后靠 job_registry 恢复 job，而本项目没有预注册
#   _execute_tasks，load_state 恢复不到，所以主动按 DB 重注册一遍。）
# ────────────────────────────────────────────────────────────
@app.on_event("startup")
def _start_scheduler_on_startup():
    if not _fs_scheduler:
        print("[startup] FastScheduler 未就绪，跳过任务恢复", flush=True)
        return
    from tools.ToolAgent_tools import _execute_tasks
    conn = _get_scheduler_conn()
    try:
        rows = conn.execute(
            "SELECT task_id, task_name, cron_expression, status "
            "FROM scheduled_tasks WHERE status IN ('active', 'paused')"
        ).fetchall()
    finally:
        conn.close()

    restored = 0
    for r in rows:
        try:
            _fs_scheduler.cron(r["cron_expression"]).do(
                _execute_tasks, r["task_id"], r["task_name"]
            )
            jobs = _fs_scheduler.get_jobs()
            new_job_id = jobs[-1]["job_id"] if jobs else ""
            # paused 任务：注册后立即暂停，保持原状态
            if r["status"] == "paused" and new_job_id:
                try:
                    _fs_scheduler.pause_job(job_id=new_job_id)
                except Exception as e:
                    print(f"[startup] 暂停任务 #{r['task_id']} 失败: {e}", flush=True)
            # 把新的 scheduler_job_id 写回 DB（pause/resume/cancel 要靠它定位）
            cn = _get_scheduler_conn()
            try:
                cn.execute(
                    "UPDATE scheduled_tasks SET scheduler_job_id = ? WHERE task_id = ?",
                    (new_job_id, r["task_id"]),
                )
                cn.commit()
            finally:
                cn.close()
            restored += 1
        except Exception as e:
            print(f"[startup] 恢复任务 #{r['task_id']} 失败: {e}", flush=True)

    _fs_scheduler.start()
    print(f"[startup] FastScheduler 已启动，恢复 {restored} 个定时任务", flush=True)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8001,
        log_level="info"
    )
