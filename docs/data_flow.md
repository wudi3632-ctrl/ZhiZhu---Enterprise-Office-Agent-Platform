# 完整工作数据流 · 企业多 Agent 系统

> 本文档记录从用户输入到最终回复的完整数据流，包括 supervisor 路由、子 agent 执行、状态迁移、前端渲染等所有环节。
> 配合 `docs/architecture.md` 食用，后者是「设计决策层」，本文是「运行时序层」。

---

## 一、系统分层概览

```
┌─────────────────────────────────────────────────────────────────┐
│  前端层（Chainlit React + custom.css + custom.js）              │
│  ────────────────────────────────────────────────────────────  │
│  · 消息气泡（user_message / assistant_message）                  │
│  · 思考过程折叠树（run / tool / llm 类型 Step）                  │
│  · 任务进度列表（task-done / task-active / task-pending）        │
│  · 拖拽上传 / 输入锁定 / 时间戳注入                              │
└──────────────────────────┬──────────────────────────────────────┘
                           │ Socket.IO (WebSocket)
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│  Web 桥接层（web/app.py + stream_handler.py + session_manager）  │
│  ────────────────────────────────────────────────────────────  │
│  · on_chat_start / on_message / on_chat_resume                  │
│  · SQLAlchemyDataLayer → chainlit_data.db (SQLite)              │
│  · 密码认证（bcrypt + users.db）                                 │
│  · LangGraph → Chainlit Step 流式桥接                            │
└──────────────────────────┬──────────────────────────────────────┘
                           │ SupervisorState
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│  Supervisor 层（Supervisor_Agent.py）                            │
│  ────────────────────────────────────────────────────────────  │
│  · supervisor_node：LLM 路由决策（structured output）            │
│  · update_tasks_node：任务状态机迁移                             │
│  · 多任务最终回复代码层拼装                                       │
└──────────────────────────┬──────────────────────────────────────┘
                           │ next_agent
           ┌───────────────┼───────────────┬───────────────┐
           ▼               ▼               ▼               ▼
      HR_Email_Agent  Knowledge_Base  Tool_Agent   Week_Report_Agent
      (邮件/简历)      (RAG 问答)      (通用工具)    （开发中）
```

---

## 二、核心数据结构

### SupervisorState（全局 orchestrator state）

| 字段 | 类型 | 作用 |
|------|------|------|
| `messages` | `list[BaseMessage]` | 完整对话历史，用 `add_messages` reducer 累积 |
| `next_agent` | `str` | supervisor 决定的下一个子 agent 名（或 `END`） |
| `tasks` | `list[str]` | 待完成任务列表，每项格式 `'[→] AgentName: 任务描述'` |
| `finished_tasks` | `list[str]` | 已完成任务列表，每项格式 `'[√] AgentName: 任务描述'` |
| `last_executed_agent` | `str` | 代码层流转用，子 agent 执行完写入自己的名字 |
| `plan_locked` | `bool` | 任务计划锁，防止 LLM 重复规划 |

**任务状态标记三态**：
- `[√]` 已完成 → 绿色（task-done）
- `[→]` 进行中 → 蓝色脉冲（task-active）
- `[ ]` 待执行 → 灰色（task-pending）

### 子 agent 独立 State

每个子 agent 有自己的 State（HREmailState / KnowledgeBaseState / ToolAgentState），**不复用** SupervisorState。子 agent 内部跑完子图后，只回传一条 `AIMessage` + `last_executed_agent` 到 supervisor state。

---

## 三、完整数据流 · 单任务场景

以「查询公司有哪些福利」为例：

```
[1] 用户输入
    │
    ▼
[2] web/app.py::on_message(message)
    · state = get_state()                      ← 从 user_session 取 SupervisorState
    · state['plan_locked'] = False             ← 新输入解锁，允许重新规划
    · user_text = message.content
    │
    ▼
[3] web/stream_handler.py::run_supervisor_stream(state, user_text)
    · state['messages'].append(HumanMessage(user_text))
    · 记录 seen_ids（避免重复渲染历史消息）
    · async with cl.Step('🤔 Thinking...', type='run'):   ← 根 Step（前端折叠锚点）
    │
    ▼
[4] graph.astream(state, stream_mode='values')
    │  ┌──────────────────────────────────────────────────────────┐
    │  │  节点 1：supervisor_node                                 │
    │  │  ────────────────────────────────────────────────────── │
    │  │  · 截断 messages 到 HISTORY_WINDOW=8 + MAX_MSG_CHARS=2000│
    │  │  · SystemMessage(supervisor_prompt) + 截断后的 messages  │
    │  │  · main_llm.ainvoke(...)  ←  structured output schema    │
    │  │  · 返回 {messages:[AIMessage], next_agent, tasks,        │
    │  │          finished_tasks, last_executed_agent}            │
    │  └──────────────────────────────────────────────────────────┘
    │           ↓ snapshot 触发前端渲染
    │  stream_handler 渲染 supervisor 的 AIMessage：
    │    · 含 tool_calls → 「Agent · 调用工具」Step
    │    · 含 {next_agent...} JSON → 「Supervisor · 路由决策」Step（json 高亮）
    │    · 普通文本 → 「Agent · 中间总结」Step
    │
    │  ┌──────────────────────────────────────────────────────────┐
    │  │  节点 2：update_tasks_node                               │
    │  │  ────────────────────────────────────────────────────── │
    │  │  · 根据 last_executed_agent 把 tasks 中对应项标记 [√]    │
    │  │  · 迁移到 finished_tasks                                 │
    │  │  · _mark_in_progress(tasks, next_agent)                  │
    │  │    把下一个 agent 的任务标 [→]                           │
    │  │  · 多任务结束触发代码层拼装最终回复（见第四节）            │
    │  └──────────────────────────────────────────────────────────┘
    │           ↓ snapshot 触发「任务进度」Step 渲染
    │  stream_handler 比较 prev_tasks vs cur_tasks，
    │  若有变化渲染 `<ul class="task-progress-list">` HTML
    │
    │  ┌──────────────────────────────────────────────────────────┐
    │  │  条件边：route_after_update                               │
    │  │  · next_agent == 'END'        → END                       │
    │  │  · next_agent == 'KB_Agent'   → KB_Agent 节点             │
    │  │  · next_agent == 'HR_Agent'   → HR_Agent 节点             │
    │  │  · next_agent == 'Tool_Agent' → Tool_Agent 节点           │
    │  └──────────────────────────────────────────────────────────┘
    │
    ▼
[5] 子 agent 节点执行（以 Knowledge_Base_Agent 为例）
    · execute(supervisor_state) → 内部编译并运行自己的子图
    · extract_agent_task(state, 'Knowledge_Base_Agent')
      ─ 从 tasks 中精准提取本 agent 的任务描述
      ─ 避免多任务时看到其他 agent 的任务导致检索偏差
    · 构造 KnowledgeBaseState，跑子图：
        START → retrieve_node → main_llm_node → END
        · retrieve_node：
            embedding_function(query) → Milvus 向量检索（top 15）
            → CrossEncoder rerank → top 3 → state['retrieved_docs']
        · main_llm_node：
            把 retrieved_docs 拼成 context → LLM with_structured_output
            → knowledgebase_schema（message/confidence/has_answer/...）
    · 子图跑完后，构造回传：
        return {
            'messages': [AIMessage(
                content=最终答案,
                additional_kwargs={'sub_agent': 'Knowledge_Base_Agent'},
            )],
            'last_executed_agent': 'Knowledge_Base_Agent',
        }
    │
    ▼
[6] 回到 supervisor graph，进入下一轮 supervisor_node
    · LLM 看到 messages 里新增的子 agent AIMessage（带 sub_agent 标记）
    · 决定 next_agent='END'（任务已完成）
    · update_tasks_node 把当前 task 标记 [√]
    │
    ▼
[7] next_agent == 'END'，graph.astream 结束
    · final_state 返回给 stream_handler
    · root_step.output = '思考完成 · 共 N 个子步骤'
    │
    ▼
[8] web/app.py::on_message 续
    · new_state = final_state
    · update_state(new_state)              ← 持久化到 user_session
    · final_text = _extract_final_text(new_state)
        ─ 倒序找最后一条「可展示」AIMessage
        ─ 跳过 tool_calls 消息、supervisor 路由 JSON
    · _stream_reply(final_text)            ← 伪流式发送「### 💡 最终回复」气泡
    │
    ▼
[9] 前端渲染
    · 「### 💡 最终回复」以打字机效果流式显示
    · custom.js IIFE#1 给气泡注入时间戳（.cl-msg-time）
    · custom.js IIFE#4 解锁输入框（loading-shimmer 消失）
```

---

## 四、完整数据流 · 多任务场景（核心）

以「**读前两封邮件并分类 + 查公司福利 + 读 test.txt 文件**」为例（3 个子任务）：

### 阶段 1：首次 supervisor 规划

```
用户：帮我读取并分类前两封邮件，然后帮我查一下公司福利有哪些，
      最后帮我读取我刚刚上传的test.txt的文件内容

supervisor_node 输出（structured）：
{
  "content": "需要执行 3 个任务：邮件分类、福利查询、文件读取",
  "next_agent": "HR_Email_Agent",
  "tasks": [
    "[ ] HR_Email_Agent: 读取并分类前两封邮件",
    "[ ] Knowledge_Base_Agent: 查询公司福利",
    "[ ] Tool_Agent: 读取 test.txt 文件内容"
  ],
  "finished_tasks": []
}

update_tasks_node：
  · _mark_in_progress(tasks, 'HR_Email_Agent')
    → tasks[0] 标记从 [ ] 变 [→]
  · plan_locked = True                  ← 锁定，防止后续轮次重新规划
```

### 阶段 2：HR_Email_Agent 执行

```
HR_Email_Agent.execute(supervisor_state)：
  · task_desc = extract_agent_task(state, 'HR_Email_Agent')
    ─ 匹配 [→] 标记且含 'HR_Email_Agent' 的任务
    ─ 清理后得到："读取并分类前两封邮件"
  · 构造 HREmailState，跑 HR 子图：
      main_llm → (有 tool_calls?) → tools → main_llm → ... → END
  · 子图内部工具调用：
      read_mail(limit=2) → 拿到 2 封 Email
      classify_mail(email) → 每封得到 class_id
  · 子图完成后，调用 _format_hr_results(state)：
      ─ 从 state['emails'] 提取每封邮件的分类
      ─ 从 state['match_results'] 提取简历匹配结果
      ─ 格式化成详细文本：
        "邮件分类（共 2 封）：
          1. 《XX主题》 发件人：a@b.com → 垃圾邮件
          2. 《YY主题》 发件人：c@d.com → 简历邮件"
  · 回传：
      {
        'messages': [AIMessage(
            content=<上面的格式化文本>,
            additional_kwargs={'sub_agent': 'HR_Email_Agent'},
        )],
        'last_executed_agent': 'HR_Email_Agent',
      }
```

### 阶段 3：任务迁移 + 路由到下一个 agent

```
回到 supervisor graph → supervisor_node 看到 HR 的 AIMessage
输出：
{
  "content": "邮件已分类完成",
  "next_agent": "Knowledge_Base_Agent",
  "tasks": ["[ ] HR_Email_Agent: ...", "[ ] Knowledge_Base_Agent: ...", "[ ] Tool_Agent: ..."],
  "finished_tasks": []
}

update_tasks_node：
  · 根据 last_executed_agent='HR_Email_Agent'
    → tasks[0] 从 [→] 改 [√]，迁移到 finished_tasks[0]
  · _mark_in_progress(tasks, 'Knowledge_Base_Agent')
    → tasks[1] 从 [ ] 改 [→]
  · 前端触发「任务进度」Step 渲染（HTML 列表 + CSS 三态样式）
```

### 阶段 4：Knowledge_Base_Agent 执行

```
KB_Agent.execute(supervisor_state)：
  · task_desc = extract_agent_task(state, 'Knowledge_Base_Agent')
    → "查询公司福利"
  · 跑 KB 子图：retrieve_node → main_llm_node
  · 回传 AIMessage（带 sub_agent='Knowledge_Base_Agent' 标记）
```

### 阶段 5：Tool_Agent 执行（读取上传文件）

```
Tool_Agent.execute(supervisor_state)：
  · task_desc = extract_agent_task(state, 'Tool_Agent')
    → "读取 test.txt 文件内容"
  · file_info = extract_file_paths_from_state(state)
    ─ 从原始 HumanMessage 中提取 "[用户上传了文件...]" 块
    ─ 拼到 user_message 内容里
  · 跑 Tool 子图：main_llm_node → tools(read_file) → main_llm_node → END
  · 回传 AIMessage（带 sub_agent='Tool_Agent' 标记）
```

### 阶段 6：多任务最终回复拼装（核心防压缩逻辑）

```
supervisor_node 看到所有子 agent 都执行完，输出 next_agent='END'。

update_tasks_node 检测到：
  · next_agent == 'END'
  · len(new_finished) >= 2  ← 多任务场景

触发 _assemble_final_reply(messages, finished_tasks)：
  ───────────────────────────────────────────────────────────
  1. 扫描 messages 中所有带 additional_kwargs['sub_agent'] 的 AIMessage
  2. 按 finished_tasks 顺序匹配每个任务到对应 agent 的输出
  3. 拼装成详细回复：

     所有任务已全部完成，详细结果如下：

     ✅ 读取并分类前两封邮件
     邮件分类（共 2 封）：
       1. 《XX主题》 发件人：a@b.com → 垃圾邮件
       2. 《YY主题》 发件人：c@d.com → 简历邮件

     ✅ 查询公司福利
     根据公司福利制度，我查到以下信息：
     1. 五险一金...
     2. 年度体检...

     ✅ 读取 test.txt 文件内容
     hello!!!我是小明，来自四川省德阳市旌阳区
  ───────────────────────────────────────────────────────────

替代 LLM 的压缩版本（LLM 自然倾向只说"所有任务已完成"），
保证用户能看到每个子 agent 的详细输出。
```

---

## 五、关键设计决策

### 1. 子 agent 输入隔离（extract_agent_task）

**问题**：旧版直接把 `messages[-1]`（用户的复合请求）传给所有子 agent。
- Tool_Agent 看到"读邮件" → 困惑回答"我无法调用 HR 工具"
- KB_Agent 拿混合 query 做向量检索 → recall 偏差

**解决**：每个子 agent 调用 `extract_agent_task(state, agent_name)` 从 tasks 列表精准提取自己的任务。

### 2. 多任务最终回复代码层拼装（_assemble_final_reply）

**问题**：即使 supervisor prompt 要求"完整保留细节"，LLM 自然倾向压缩成"所有任务已完成"一行话。

**解决**：当 `next_agent=END && finished_tasks>=2` 时，绕过 LLM，直接扫描 `additional_kwargs['sub_agent']` 标记的 AIMessage，按任务顺序拼装详细回复。

### 3. 子 agent 输出 sub_agent 标记

**问题**：拼装最终回复时，如何识别 messages 中哪条 AIMessage 是哪个子 agent 的输出？

**解决**：所有子 agent 回传时统一加 `additional_kwargs={'sub_agent': 'AgentName'}`，让 supervisor 代码层精准定位。

### 4. 消息截断（防 token 爆炸）

**问题**：随着多轮对话，messages 越来越长，LLM 输入 token 爆炸。

**解决**：`HISTORY_WINDOW=8` 只取最近 8 条 + `MAX_MSG_CHARS=2000` 单条截断。
- state['messages'] 保留完整历史（用于前端展示和最终回复拼装）
- LLM 输入只看截断后的窗口

### 5. 三层 JSON 鲁棒性（supervisor 路由）

**问题**：LLM 偶尔不按 structured output schema 输出，直接给纯 JSON 字符串甚至带 markdown 围栏。

**解决**：三层降级：
1. `with_structured_output(SupervisorSchema)` — 首选 pydantic 强约束
2. 裸 LLM + 手动 JSON 解析（容忍 ```json 围栏）
3. 关键字路由（END / HR / KB / Tool 关键字匹配）

### 6. plan_locked 任务计划锁

**问题**：supervisor 在多轮中可能重新规划 tasks，覆盖之前的进度。

**解决**：首次规划后 `plan_locked=True`，后续轮次跳过 tasks 字段。每次用户新输入（on_message）由 web 层解锁。

---

## 六、前端渲染数据流

### Chainlit Step 类型映射

| LangGraph 中间产物 | Chainlit Step 类型 | 前端显示 |
|--------------------|--------------------|---------|
| supervisor 的路由 JSON AIMessage | `type='llm'`, `language='json'` | 「Supervisor · 路由决策」+ JSON 高亮 |
| 任何带 tool_calls 的 AIMessage | `type='tool'` | 「Agent · 调用工具」+ 工具签名 |
| ToolMessage（工具返回） | `type='tool'` | 「工具结果 · {name}」+ JSON 美化 |
| 子 agent 的中间 AIMessage | `type='llm'` | 「Agent · 中间总结」 |
| 任务进度变化 | `type='run'` | 「✅ 任务进度」+ HTML 列表 |

### CSS 三态可视化

| 状态 | CSS 类 | 视觉 |
|------|--------|------|
| 已完成 | `.task-done` | 绿色 + 删除线 + 微淡化 |
| 进行中 | `.task-active` | 蓝色 + 字重加重 + 脉冲发光动画 |
| 待执行 | `.task-pending` | 灰色 |

### 思考过程时间线（步骤圆点）

| 状态 | 颜色 | 大小 | 动画 |
|------|------|------|------|
| 已完成 | 绿色 #10b981 | 7px | 静态实心圆 |
| 进行中 | 蓝色 #3b82f6 | 9px | 脉冲缩放 + 雷达扩散光环 |
| 错误 | 红色 #ef4444 | 8px | 静态实心圆 |

---

## 七、持久化数据流

### 数据库分层

| DB | 位置 | 作用 |
|----|------|------|
| `users.db` | `Agentic_AI/users.db` | 业务用户表（bcrypt 密码 + role） |
| `chainlit_data.db` | `Agentic_AI/chainlit_data.db` | 对话持久化（threads/steps/elements/feedbacks） |

### chainlit_data.db 表结构

- **users** — Chainlit 内部用户映射（identifier 来自 password_auth_callback）
- **threads** — 对话线程（id/userId/name/...）
- **steps** — 所有 Step（含 user_message/assistant_message/run/tool/llm 类型）
- **elements** — 文件/图片等附件
- **feedbacks** — 消息点赞/点踩

### 持久化时机

- `cl.Step.send()` / `cl.Step.update()` 触发 `data_layer.create_step()`
- 用 `@queue_until_user_message()` 装饰，首次用户消息前会队列累积
- 用 `asyncio.create_task(...)` fire-and-forget，失败仅 log 不阻塞主流程

### on_chat_resume 恢复流程

```
用户切换到历史对话
    │
    ▼
Chainlit 触发 on_chat_resume(thread)
    │
    ▼
1. _ensure_schema()             ← 建表 + 增量迁移
2. _register_current_user()     ← 把当前用户写入 users 表
3. 遍历 thread['messages']，重建 SupervisorState：
     · 剥掉 '### 💡 最终回复' 锚点
     · 按 author 区分 HumanMessage / AIMessage
     · 清空 tasks/finished_tasks/next_agent（无法从文本恢复）
4. cl.user_session.set('supervisor_state', state)
5. 发送 "↩️ 已恢复历史会话" 消息
```

### 已知限制

- LangGraph 的 `tool_calls` metadata 不会持久化（Chainlit 只存 content 文本）
- 恢复的 state 是「对话历史文本版」，无法继续半途而废的工具调用
- 但 LangGraph 可基于上下文继续对话

---

## 八、文件上传数据流

```
[1] 用户拖拽文件到聊天框（custom.js IIFE#3）
    · capture phase 拦截 drop 事件（避免 Chainlit react-dropzone 重复上传）
    · stopPropagation + dispatch change → 只上传一次
    │
    ▼
[2] Chainlit 保存到本地临时目录，cl.File 附加到 message.elements
    │
    ▼
[3] web/app.py::on_message 提取路径
    · for el in message.elements:
        if isinstance(el, cl.File): uploaded_files.append((name, path))
    · 把路径注入 user_text：
        "[用户上传了文件，已保存到本地临时目录]
         - test.txt：C:/temp/xxx.txt

         用户的实际需求：读取上述文件"
    │
    ▼
[4] supervisor 看到路径，路由到 Tool_Agent
    · Tool_Agent.execute 通过 extract_file_paths_from_state 提取路径
    · read_file 工具读取内容
    │
    ▼
[5] finally 块清理临时文件（无论成功/失败/异常）
    · os.remove(safe_path)
```

---

## 九、关键文件索引

| 文件 | 职责 |
|------|------|
| `web/app.py` | Chainlit 入口，认证/会话/消息分发 |
| `web/stream_handler.py` | LangGraph → Chainlit Step 流式桥接 |
| `web/session_manager.py` | user_session state 存取 |
| `web/auth_manager.py` | bcrypt 密码认证 + users.db |
| `Agentic_AI/Supervisor_Agent.py` | supervisor graph + 任务状态机 + 最终回复拼装 |
| `Agentic_AI/HR_Email_Agent.py` | HR 子图（邮件分类/简历匹配） |
| `Agentic_AI/Knowledge_Base_Agent.py` | KB 子图（Milvus 检索 + rerank） |
| `Agentic_AI/ToolAgent.py` | 通用工具子图 |
| `Agentic_AI/Week_Report_Agent.py` | 周报子图（开发中） |
| `Agentic_AI/define/define_state.py` | 所有 State TypedDict + Schema + 辅助函数 |
| `Agentic_AI/define/define_prompt.py` | 所有 LLM prompt |
| `Agentic_AI/tools/HR_Email_tools.py` | HR 邮件工具集 |
| `Agentic_AI/tools/ToolAgent_tools.py` | 通用工具集 |
| `Agentic_AI/my_config/` | LLM/Milvus/邮箱 配置 |
| `public/custom.css` | 前端样式（步骤圆点/任务进度/时间戳/拖拽） |
| `public/custom.js` | 前端脚本（时间戳注入/状态清理/拖拽/输入锁） |

---

*最后更新：2025 年 · 基于 Chainlit 2.11.1 + LangGraph + Milvus + DeepSeek/Qwen*
