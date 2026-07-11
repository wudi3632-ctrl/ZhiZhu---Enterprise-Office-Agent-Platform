<div align="center">

# 智助 · ZhiZhu
### 企业办公多智能体协作平台 · Enterprise Office Multi-Agent Platform

基于 **LangGraph 监督者架构** 的企业级办公自动化系统：一个路由大模型（Supervisor）读取用户意图、拆解任务清单，并把子任务分发给专职智能体——HR 邮件/招聘、内部知识库问答（RAG）、会议纪要（语音转写 + 结构化解析）、通用工具与定时任务。前端 Vue 3 + Tailwind，后端 FastAPI，通过 SSE / WebSocket 流式呈现推理过程与任务进度。

中文优先 · 对接智谱 GLM · 本地化向量检索（Milvus + BGE）· 本地化语音识别（FunASR）

![Python](https://img.shields.io/badge/Python-3.12-blue)
![LangGraph](https://img.shields.io/badge/LangGraph-1.2-0a0a0a)
![Vue](https://img.shields.io/badge/Vue-3.4-42b883)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688)
![License](https://img.shields.io/badge/License-MIT-yellow)

</div>

---

## 📸 项目展示

<p align="center">
  <img src="picture/img1.png" alt="定时任务管理界面" width="860"/>
</p>
<p align="center"><sub>定时任务管理 —— 可视化管理 Cron 定时任务，实时查看运行状态与执行结果（如每日 AI 行业新闻搜索、睡觉提醒）</sub></p>

<br/>

<p align="center">
  <img src="picture/img2.png" alt="多智能体对话与联网搜索" width="860"/>
</p>
<p align="center"><sub>多智能体对话 + 联网搜索 —— 调用联网搜索并结构化呈现结果，「思考过程」可展开查看多智能体编排步骤</sub></p>

---

## 目录

- [一、项目简介](#一项目简介)
- [二、核心特性](#二核心特性)
- [三、系统架构](#三系统架构)
- [四、子智能体一览](#四子智能体一览)
- [五、技术栈](#五技术栈)
- [六、项目结构](#六项目结构)
- [七、快速开始](#七快速开始)
- [八、配置说明](#八配置说明)
- [九、脚本工具](#九脚本工具)
- [十、Web API](#十web-api)
- [十一、路线图与已知限制](#十一路线图与已知限制)
- [十二、许可证](#十二许可证)

---

## 一、项目简介

**智助（ZhiZhu）** 是一套面向企业的「办公副驾」智能体平台。用户只需用自然语言提出需求，系统会自动：

1. **理解意图、规划任务** —— Supervisor 大模型把一句话拆成可执行的任务清单（如「读邮件 → 筛简历 → 回复」）。
2. **分派专职智能体** —— 按任务性质路由到对应子智能体，各自带着自己的工具集独立工作。
3. **多智能体结果拼装** —— 多个任务的结果按顺序拼成完整回复，不被 Supervisor 压缩成一行。
4. **流式可视化** —— 推理过程、任务进度、子智能体切换全程在前端实时呈现。

它天然为中文办公场景设计：对接 **QQ 邮箱**、调用 **智谱 GLM**、用 **ModelScope** 下载中文语音/向量模型、联网搜索默认限定中国区。

> 本项目兼具科研属性（多智能体编排、RAG、ASR 的工程化落地），适合作为企业级 LangGraph 应用的参考实现。

---

## 二、核心特性

- 🧠 **监督者 + 子智能体（Hub-and-Spoke）架构**：单一 `supervisor_graph` 编排，子智能体各自编译独立 ReAct 子图，互不污染状态。
- 📋 **任务状态机**：`[ ]` 待执行 → `[→]` 进行中 → `[√]` 已完成；`plan_locked` 机制防止大模型中途乱改计划。
- 🔗 **多智能体结果无损拼装**：`_assemble_final_reply()` 绕过 LLM，直接按子智能体标签顺序拼接完整输出。
- 🛡️ **企业级健壮性**：异步重试（指数退避）、分级超时、三层 JSON 解析兜底（结构化输出 → 手动提取 → 关键词路由），任一子智能体异常都不会击穿主流程。
- 📧 **HR 邮件全链路**：IMAP 收件 → 邮件分类 → 简历解析（PDF/DOCX，含 Word 文本框）→ RAG 岗位匹配 → SMTP 自动回复。
- 🔍 **本地化 RAG**：BGE embedding + BGE CrossEncoder 重排 + Milvus 向量库，全程本地、不烧 API token。
- 🎙️ **会议纪要**：FunASR（paraformer + VAD + 标点）长语音转写，自动重采样到 16kHz mono，再用大模型抽成六段式结构化纪要。
- 🗓️ **定时任务（Cron）**：FastScheduler + SQLite 持久化，回调可直接再次驱动整个 Supervisor 图。
- 🖥️ **流式 Web UI**：SSE 推送推理过程与任务进度，支持文件上传、会话历史、定时任务可视化管理。

---

## 三、系统架构

### 监督者编排流

```mermaid
flowchart TD
    U([👤 用户输入]) --> SV[Supervisor<br/>路由 + 规划任务清单]
    SV -->|decide_agent| R{路由}
    R -->|HR_Email_Agent| A1[HR 邮件智能体]
    R -->|Knowledge_Base_Agent| A2[知识库智能体]
    R -->|Meeting_Minutes_Agent| A3[会议纪要智能体]
    R -->|Tool_Agent| A4[通用工具智能体]
    R -->|Week_Report_Agent| A5[周报智能体<br/>开发中]
    A1 & A2 & A3 & A4 & A5 --> UT[update_tasks<br/>任务状态迁移]
    UT --> SV
    SV -->|next_agent=END<br/>且多任务| ASM[_assemble_final_reply<br/>拼装完整回复]
    ASM --> O([💬 流式回复用户])
```

### 子智能体内部的 ReAct 循环

带工具的子智能体（HR / Meeting / Tool）各自编译一张独立的 `StateGraph`：

```
START → main_llm(LLM.bind_tools) ──should_tools──> ToolNode ──> main_llm …(无 tool_calls 即终止)
```

每个子智能体执行结束只回传**一条 AIMessage + `last_executed_agent` 标记**给父状态，避免历史污染。

<details>
<summary><b>📐 状态与健壮性细节</b></summary>

- **`SupervisorState`**：`messages / next_agent / tasks / finished_tasks / last_executed_agent / plan_locked`
- **三层 JSON 兜底**：① `with_structured_output(json_mode)` → ② 原始输出 + `_extract_json()`（兼容 ```json 代码块与夹叙夹议）→ ③ `_keyword_route()`（零 LLM 关键词路由）
- **历史截断**：Supervisor 仅取最近 20 条非系统消息，单条消息上限 8000 字符
- **并发限流**：HR / Meeting 工具链用 `asyncio.Semaphore(3)` 控制 LLM 并发，规避智谱 429
- **可观测性**：`utils/monitoring.py` 的 `MetricsCollector` 单例在内存累计重试/超时/失败计数；全链路 `[耗时]` / `[update_tasks]` / `[安全阀]` 日志打印

</details>

---

## 四、子智能体一览

| 智能体 | 职责 | 工具 | 模型档位 |
|---|---|---|---|
| **HR_Email_Agent** | 收件 → 分类 → 简历解析 → 岗位 RAG 匹配 → 自动回复 | `read_and_classify_mail` · `parse_resume_and_RAG_search` · `send_mail` | high / mid |
| **Knowledge_Base_Agent** | 内部文档检索问答（BGE embed → Milvus top-15 → CrossEncoder 重排 top-3 → 生成） | 直接调用 `model_cache`（无 `@tool`） | base |
| **Meeting_Minutes_Agent** | 会议录音 → 逐字稿（FunASR）→ 结构化纪要（六段式 schema） | `audio_to_text` · `parse_text` | mid（编排）/ high（解析） |
| **Tool_Agent** | 文件读写、Tavily 联网搜索、Cron 定时任务全生命周期 CRUD | `read_file` · `write_file` · `web_search` · 7 个定时任务工具 | mid |
| **Week_Report_Agent** | 周报生成（**开发中，当前为占位实现**） | — | — |

> **关于模型档位**：`high`（≈ glm-4.7/glm-5.1，复杂结构化抽取）、`mid`（≈ glm-4.7，工具调用编排）、`base`（≈ glm-4-flash，轻量任务）。可在 `.env` 中按需调整。

---

## 五、技术栈

### 后端（Python 3.12，conda 环境 `agent`）

| 领域 | 选型 |
|---|---|
| 智能体编排 | `langchain==1.3.11` · `langchain-openai==1.3.3` · `langgraph==1.2.8` |
| LLM 客户端 | `langchain_openai.ChatOpenAI` 对接智谱 GLM（OpenAI 兼容端点） |
| Web 服务 | `fastapi==0.115.0` · `sse-starlette==2.1.3` · `uvicorn[standard]==0.32.0` · `websockets>=14,<16` |
| 向量库 / Embedding | `pymilvus==2.4.15` · `pymilvus-model==0.3.2` · `sentence-transformers==5.6.0` · `transformers==5.13.0` · `torch==2.12.1` |
| 语音识别 | FunASR（paraformer + fsmn-vad + ct-punc）· `soundfile` · `scipy` |
| 定时任务 | `fastscheduler[cron]==0.2.1` |
| 搜索 / 文档解析 | `tavily-python==0.7.26` · `PyMuPDF==1.28.0` · `python-docx==1.2.0` · `beautifulsoup4==4.15.0` |
| 其它 | `jieba==0.42.1`（FunASR 标点模型依赖）· `matplotlib==3.11.0` |

> 完整版本锁定与依赖说明见 [`requirements.txt`](requirements.txt)（根目录文件为权威，`web/backend/requirements.txt` 已过时）。

### 前端（`web/frontend`）

| 领域 | 选型 |
|---|---|
| 框架 | Vue 3.4（Composition API）· Vue Router 4.4 |
| 状态管理 | Pinia 2.1 |
| 构建 | Vite 5.3 · TypeScript 5.4 |
| 样式 | **Tailwind CSS 3.4** + 手写 Vue 组件 |
| 数据/渲染 | axios · marked · highlight.js · DOMPurify |

> 说明：本仓库前端使用 **Tailwind + 手写组件**，未使用 Element Plus（与 `web/README.md` 的旧描述不符，以本文件为准）。

### 外部依赖

- **智谱 GLM API** —— 三档模型由 `HIGH/MID/BASE_MODEL_NAME` 配置，共用一个 `BASE_URL` + `API_KEY`
- **Milvus** 向量库 —— `knowledge_base`（内部文档）+ `job_positions`（简历岗位匹配）两个集合；本地 standalone 或 Zilliz Cloud 均可
- **QQ 邮箱** —— IMAP `imap.qq.com:993` 收信 / SMTP 发信，使用授权码（`AUTH_CODE`）而非登录密码
- **Tavily** —— 联网搜索（默认 `country='china'`）
- **本地模型**（按需下载，约 4GB+）：BGE embedding、BGE reranker、FunASR 三件套

---

## 六、项目结构

```
agent-system/
├── agents/                         # 核心多智能体系统
│   ├── Supervisor_Agent.py         # 监督者图 + 任务状态机 + 结果拼装；含 CLI main()
│   ├── HR_Email_Agent.py           # HR 子智能体：收件→分类→简历→RAG→回复
│   ├── Knowledge_Base_Agent.py     # 知识库子智能体：检索→重排→生成（RAG）
│   ├── Meeting_Minutes_Agent.py    # 会议纪要子智能体：转写→结构化解析
│   ├── ToolAgent.py                # 通用工具子智能体：文件/搜索/定时任务
│   ├── define/
│   │   ├── define_state.py         # 全部状态、Pydantic schema、路由 Literal、任务辅助函数
│   │   └── define_prompt.py        # 全部系统提示词（监督者/分类/解析/知识库/工具/会议）
│   ├── tools/
│   │   ├── HR_Email_tools.py       # @tool 收件分类 / 简历解析RAG / 发信
│   │   ├── ToolAgent_tools.py      # @tool 文件读写 / 联网搜索 / 定时任务CRUD
│   │   ├── MeetingMinutes_tools.py # @tool 语音转写(FunASR) / 结构化解析
│   │   └── QQMailClient.py         # QQ 邮箱 IMAP/SMTP 客户端
│   ├── my_config/agent_config.py   # .env 驱动的全部配置（模型/重试/超时/Milvus/邮件/ASR）
│   ├── utils/
│   │   ├── robustness.py           # async_retry / async_timeout / 指数退避
│   │   └── monitoring.py           # MetricsCollector 内存计数单例
│   ├── scheduler/db.py             # 定时任务 SQLite 表（agents/data/scheduler.db）
│   ├── models/                     # 本地模型权重（gitignored，按脚本下载）
│   └── data/                       # 运行期 SQLite（scheduler.db / sessions.db）
├── backend/core/model_cache.py     # 懒加载单例：embedding / 重排器 / Milvus / FunASR
├── web/
│   ├── start.bat                   # Windows 一键启动
│   ├── backend/
│   │   ├── main.py                 # 完整 FastAPI 服务：SSE/WS/会话/上传/定时任务CRUD
│   │   ├── main_simple.py          # 仅前端的 Mock 后端（无 agent 依赖）
│   │   ├── sessions_store.py       # 会话 SQLite 持久化
│   │   └── uploads/                # 上传临时目录（1 小时 TTL 自动清理）
│   └── frontend/                   # Vue 3 + Pinia + Vite + Tailwind 前端
├── scripts/
│   ├── download_asr_models.py      # 从 ModelScope 下载 FunASR 三件套
│   ├── setup_knowledge_base.py     # Milvus 知识库集合 初始化/灌数/查询/统计/删除 CLI
│   └── test_asr_load.py            # ASR 冒烟测试：重采样 + 转写
├── docs/                           # 数据流文档 + 架构图（excalidraw）+ ASR 示例音频
├── volumes/milvus/                 # 本地 Milvus 数据目录
├── requirements.txt                # 权威 Python 依赖（Python 3.12）
├── .env.example                    # 配置模板（复制为 .env 填入真实值）
└── README.md                       # 本文件
```

---

## 七、快速开始

### 1. 环境准备

| 依赖 | 版本 / 说明 |
|---|---|
| Python | 3.12（推荐用 conda：`conda create -n agent python=3.12`）|
| Node.js | 18+（前端构建）|
| Milvus | 2.4+（本地 standalone 或 Zilliz Cloud）|
| 智谱 GLM API Key | [开放平台](https://open.bigmodel.cn/) 申请 |
| （可选）Tavily Key | 联网搜索；QQ 邮箱授权码：HR 邮件功能 |

> **关于 torch**：`requirements.txt` 默认装 `torch==2.12.1`（PyPI 默认即 CUDA 轮子，约 2.5GB）。本项目的 BGE/FunASR 推理实际跑在 **CPU** 上，CUDA 仅下载不强制使用；若想省下载可改用 CPU 轮子。

### 2. 安装后端依赖

```bash
conda create -n agent python=3.12 -y
conda activate agent
pip install -r requirements.txt
```

### 3. 配置环境变量

```bash
cp .env.example .env        # Windows: copy .env.example .env
# 然后编辑 .env，填入 GLM API_KEY、邮箱、Milvus、Tavily 等
```

详见 [八、配置说明](#八配置说明)。

### 4. 下载本地模型（按需）

```bash
# FunASR 语音识别三件套（会议纪要功能必需，约 3GB）
python scripts/download_asr_models.py

# BGE embedding / reranker 与 Milvus 集合初始化（知识库功能必需）
python scripts/setup_knowledge_base.py init
python scripts/setup_knowledge_base.py seed
```

模型默认下载到 `agents/models/`（已被 gitignore，不会进仓库）。

### 5. 启动服务

**方式 A — 一键启动（Windows）**

```bash
cd web
start.bat        # ⚠️ 默认启动的是 mock 后端 main_simple.py
```

> ⚠️ `start.bat` 默认拉起 `main_simple.py`（仅返回假数据的 Mock 后端）。**要跑完整系统，请把脚本里的 `main_simple.py` 改为 `main.py`**。

**方式 B — 分别启动（推荐）**

```bash
# 后端（完整 agent 系统）
cd web/backend
python main.py            # → http://127.0.0.1:8001  (Swagger: /docs)

# 前端
cd ../frontend
npm install
npm run dev               # → http://localhost:3000
```

**方式 C — 纯命令行（无 Web）**

```bash
python agents/Supervisor_Agent.py    # stdin/stdout REPL
```

---

## 八、配置说明

所有配置由 `agents/my_config/agent_config.py` 经 `python-dotenv` 读取。完整键名见 [`.env.example`](.env.example)，关键项：

| 分类 | 键 | 说明 |
|---|---|---|
| **LLM** | `HIGH/MID/BASE_MODEL_NAME` | GLM 三档模型 ID |
| | `API_KEY` / `BASE_URL` | 智谱 OpenAI 兼容端点 |
| | `TEMPERATURE` / `MAX_TOKENS` | 默认 8192，防 JSON 输出截断 |
| **邮件** | `EMAIL_ADDR` / `AUTH_CODE` | QQ 邮箱地址 + 授权码（非登录密码）|
| **Milvus** | `URI` / `TOKEN` / `DB_NAME` | 本地默认 `root:Milvus` |
| **本地模型** | `EMBEDDING/RERANK_MODEL_PATH` | BGE 向量/重排模型 |
| | `ASR_MODEL_PATH` (+`VAD`/`PUNC`) | FunASR 三件套 |
| **搜索** | `TAVILY_API_KEY` | 联网搜索 |
| **健壮性** | `LLM_MAX_RETRIES` / `TIMEOUT_*` 等 | 重试与分级超时（均有默认值，可选）|

> `.env` 中的模型路径是相对路径，会随运行目录漂移；`model_cache._resolve_model_path()` 会自动在「原样 / 项目根 / agents/」三处尝试解析，无需手动改绝对路径。

---

## 九、脚本工具

| 脚本 | 作用 |
|---|---|
| `scripts/download_asr_models.py` | 用 `modelscope.snapshot_download` 拉取 FunASR 三件套到 `agents/models/asr/`（已存在则跳过；选 ModelScope 是为国内网络可达）|
| `scripts/setup_knowledge_base.py` | Milvus 知识库集合 CLI：`init`（建表+索引）/ `seed`（灌示例文档）/ `stats`（行数）/ `query "问题"`（检索测试）/ `drop --yes`（删除）|
| `scripts/test_asr_load.py` | ASR 冒烟测试：`python test_asr_load.py <音频>`，自动重采样到 16k mono 并转写（wav/mp3/flac/ogg 直接处理，m4a/aac 需 ffmpeg）|

---

## 十、Web API

后端 `web/backend/main.py` 暴露的主要端点：

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/chat/stream` | SSE 流式对话 |
| `WS` | `/api/chat/ws` | WebSocket 双向对话 |
| `POST` | `/api/upload` | 多文件上传（`web/backend/uploads/`，1 小时 TTL）|
| `GET` | `/health` | 健康检查 |
| `GET/DELETE` | `/api/sessions[/{id}]` | 会话列表 / 详情 / 删除 |
| `GET/POST/DELETE` | `/api/scheduled-tasks[/{id}]` | 定时任务 CRUD |
| `POST` | `/api/scheduled-tasks/{id}/{pause,resume,run}` | 暂停 / 恢复 / 立即执行 |

交互式文档：启动后端后访问 `http://127.0.0.1:8001/docs`。

---

## 十一、路线图与已知限制

**开发中 / 计划中**
- 🔨 **周报智能体（Week_Report_Agent）**：当前为占位实现，返回固定文案，待实现待办抽取与 OA 推送
- 📋 用户认证体系、对话导出、主题切换、PWA / 桌面端

**已知限制**
- `docs/data_flow.md` 的部分章节（1/6/7/8）仍描述**已退役的 Chainlit + Socket.IO 架构**；当前 Web 层为 FastAPI + SSE + Vue 3，以本 README 与代码为准。
- `web/start.bat` 默认启动 Mock 后端 `main_simple.py`，跑完整系统需手动改指 `main.py`。
- 仓库不含自动化测试与 CI；唯一的「测试」是 `scripts/test_asr_load.py` 手动冒烟。
- 项目深度绑定中国区服务（智谱 GLM、QQ 邮箱、ModelScope、Tavily 中国区搜索），开箱面向国内部署。

---

## 十二、许可证

本项目采用 **MIT License**。

---

<div align="center">

**Made with ❤️ by ZhiZhu Team**

*多智能体编排 · 本地化推理 · 中文办公场景*

</div>
