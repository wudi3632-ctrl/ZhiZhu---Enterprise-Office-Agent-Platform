"""
FastAPI 后端服务 - 简化版（不依赖完整Agent系统）
用于前端开发和测试
"""
import os
import sys
import json
import asyncio
import uuid
from typing import AsyncGenerator, Dict, Any, Optional
from datetime import datetime
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sse_starlette.sse import EventSourceResponse
from pydantic import BaseModel
from pathlib import Path


# 数据模型
class ChatMessage(BaseModel):
    message: str
    session_id: Optional[str] = None


class StreamEvent(BaseModel):
    type: str  # 'thought', 'agent_switch', 'task_update', 'final', 'error'
    data: Dict[str, Any]
    timestamp: str


# 应用初始化
app = FastAPI(
    title="Multi-Agent System API",
    description="企业级多Agent协作系统后端服务 - 简化版",
    version="1.0.0"
)

# CORS配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# 会话存储
sessions: Dict[str, Dict[str, Any]] = {}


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


manager = ConnectionManager()


def get_or_create_session(session_id: Optional[str]) -> str:
    """获取或创建会话"""
    if session_id and session_id in sessions:
        return session_id
    new_session_id = str(uuid.uuid4())
    sessions[new_session_id] = {
        "messages": [],
        "created_at": datetime.now().isoformat()
    }
    return new_session_id


async def stream_agent_events(
    user_message: str,
    session_id: str
) -> AsyncGenerator[Dict[str, Any], None]:
    """流式生成Agent执行事件 - 模拟版"""

    try:
        # 思考开始
        yield {
            "type": "thought_start",
            "data": {
                "message": "正在分析您的需求...",
                "agent": "supervisor"
            },
            "timestamp": datetime.now().isoformat()
        }

        await asyncio.sleep(0.5)

        # 分析用户意图，决定调用哪个Agent
        agent_to_call = "supervisor"
        task = "处理您的请求"

        user_lower = user_message.lower()

        if any(k in user_lower for k in ['邮件', 'mail', 'email']):
            agent_to_call = "HR_Email_Agent"
            task = "读取并分类邮件"
        elif any(k in user_lower for k in ['周报', '报告', '总结']):
            agent_to_call = "Week_Report_Agent"
            task = "生成工作周报"
        elif any(k in user_lower for k in ['知识库', '制度', '年假', '考勤']):
            agent_to_call = "Knowledge_Base_Agent"
            task = "查询知识库"
        elif any(k in user_lower for k in ['文件', '读取', '写入', '搜索']):
            agent_to_call = "Tool_Agent"
            task = "执行工具操作"

        # Agent切换
        if agent_to_call != "supervisor":
            agent_names = {
                "HR_Email_Agent": "邮件处理专家",
                "Week_Report_Agent": "周报助手",
                "Knowledge_Base_Agent": "知识库顾问",
                "Tool_Agent": "工具操作员"
            }
            yield {
                "type": "agent_switch",
                "data": {
                    "from": "supervisor",
                    "to": agent_to_call,
                    "agent_display": agent_names.get(agent_to_call, agent_to_call)
                },
                "timestamp": datetime.now().isoformat()
            }

            await asyncio.sleep(0.3)

            # 任务进度
            yield {
                "type": "task_progress",
                "data": {
                    "task": task,
                    "status": "in_progress",
                    "index": 0
                },
                "timestamp": datetime.now().isoformat()
            }

            await asyncio.sleep(1.5)

            # 任务完成
            yield {
                "type": "task_complete",
                "data": {
                    "task": task,
                    "status": "completed"
                },
                "timestamp": datetime.now().isoformat()
            }

        await asyncio.sleep(0.5)

        # 生成回复
        response = generate_mock_response(user_message, agent_to_call)

        yield {
            "type": "final",
            "data": {
                "content": response,
                "agent": "supervisor"
            },
            "timestamp": datetime.now().isoformat()
        }

        # 更新会话
        sessions[session_id]["messages"].append({
            "role": "user",
            "content": user_message,
            "timestamp": datetime.now().isoformat()
        })
        sessions[session_id]["messages"].append({
            "role": "assistant",
            "content": response,
            "timestamp": datetime.now().isoformat()
        })

    except Exception as e:
        yield {
            "type": "error",
            "data": {
                "error": str(e),
                "message": "处理过程中出现错误"
            },
            "timestamp": datetime.now().isoformat()
        }


def generate_mock_response(user_message: str, agent: str) -> str:
    """生成模拟回复"""

    responses = {
        "HR_Email_Agent": f"""## 邮件处理完成

我已经为您分析了最近的邮件情况：

### 📧 收件箱概况
- 总邮件数：15封
- 简历邮件：3封
- 业务邮件：10封
- 垃圾邮件：2封

### ✅ 简历筛选结果
1. **张三** - Python后端工程师
   - 匹配度：92%
   - 状态：已发送面试邀请

2. **李四** - 数据分析师
   - 匹配度：78%
   - 状态：进入人才库

### 📝 建议操作
- 优先处理张三的面试安排
- 其他简历已自动分类保存

如需查看具体邮件内容，请告诉我。""",

        "Week_Report_Agent": f"""## 本周工作周报已生成

### 📊 工作概况
- 完成项目：3个
- 代码提交：15次
- 会议参与：8场
- 文档编写：5份

### ✅ 主要成果
1. **多Agent系统前端开发**
   - 完成Vue3界面搭建
   - 集成Element Plus组件
   - 实现响应式设计

2. **后端API优化**
   - 添加SSE流式通信
   - 实现WebSocket支持
   - 优化错误处理

3. **系统测试**
   - 完成功能测试
   - 修复已知问题
   - 性能优化

### 📋 下周计划
- 完善用户认证
- 添加数据统计
- 部署上线

需要调整任何内容请告诉我！""",

        "Knowledge_Base_Agent": f"""## 知识库查询结果

根据您的查询，我找到以下相关信息：

### 💡 年假制度
根据《员工手册V2.3》第三章规定：
- 工龄1-3年：5天年假
- 工龄3-10年：10天年假
- 工龄10年以上：15天年假

### 📅 注意事项
- 入职当年按剩余月份折算
- 年假需提前申请
- 当年未休完的年假可结转至次年3月

### 📞 如有疑问
请联系HR部门：hr@company.com

还需要了解其他制度吗？""",

        "Tool_Agent": f"""## 工具执行完成

### 🔧 执行结果
已根据您的要求完成操作：

**任务**：{user_message}

**状态**：✅ 成功完成

**详情**：
- 文件读取正常
- 数据处理无误
- 结果已保存

### 📁 输出文件
处理结果已保存至：`/output/result.json`

### 🔄 后续操作
如需修改参数或重新执行，请告诉我。"""
    }

    default_response = f"""## 收到您的消息

您说的是："{user_message}"

### 🤖 我可以帮您：
- 📧 处理邮件和简历
- 📊 生成工作周报
- 💡 查询公司制度
- 🔨 执行工具操作

请告诉我具体需要什么帮助？"""

    return responses.get(agent, default_response)


# API端点
@app.get("/")
async def root():
    return {
        "service": "Multi-Agent System API",
        "version": "1.0.0 (简化版)",
        "status": "running",
        "note": "这是简化版后端，用于前端测试。完整功能需要连接Agent系统。"
    }


@app.get("/health")
async def health():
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
            async for event in stream_agent_events(message.message, session_id):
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
            "tasks": [],
            "finished_tasks": [],
            "next_agent": ""
        }
    }


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    """删除指定会话"""
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    del sessions[session_id]
    return {"message": "Session deleted"}


if __name__ == "__main__":
    import uvicorn

    print("\n" + "="*60)
    print("🚀 多Agent系统后端服务 - 简化版")
    print("="*60)
    print("📍 API地址: http://127.0.0.1:8001")
    print("📖 文档: http://127.0.0.1:8001/docs")
    print("💡 提示: 这是简化版，用于前端测试")
    print("="*60 + "\n")

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8001,
        log_level="info"
    )
