from ast import Dict
from typing import Annotated, Literal
from torch.nn import Upsample
from typing_extensions import TypedDict
from pydantic import Field, BaseModel
from datetime import datetime
from langchain_core.messages import BaseMessage
from langgraph.graph import add_messages
import re


# ─────────────────────────────────────────────
# 多任务场景：子 agent 专属任务提取
# ─────────────────────────────────────────────
def extract_agent_task(state: dict, agent_name: str):
    """从 state 的 tasks 中提取指定 agent 当前应处理的具体任务描述。

    多任务场景下，用户的原始 HumanMessage 包含所有任务（如"读邮件+查福利+读文件"），
    如果直接把原始消息传给子 agent，子 agent 会看到不属于自己的任务导致混淆：
      · Tool_Agent 看到"读邮件"→ 回答"我无法调用 HR 工具"
      · KB_Agent 拿混合 query 做向量检索 → recall 偏差 + LLM 判 has_answer=false

    本函数从 tasks 列表中精准提取当前 agent 的任务，去掉 agent 名前缀和状态标记。

    查找优先级：
      1. tasks 中标记为 [→]（进行中）的任务 — supervisor 路由时由 _mark_in_progress 标记
      2. tasks 中含 agent_name 且未完成 [√] 的任务
      3. 兜底返回 None（调用方自行 fallback）

    返回：干净的任务描述字符串，或 None
    """
    tasks = list(state.get('tasks', []))

    target = None
    # 1. 优先找 [→] 标记且属于本 agent 的任务（supervisor 路由时标记的「进行中」任务）
    #    必须同时匹配 agent_name，避免路由与标记不同步时跨 agent 拿到任务
    for t in tasks:
        if isinstance(t, str) and '[→]' in t and agent_name in t:
            target = t
            break

    # 2. 找含 agent_name 且未完成的任务
    if not target:
        for t in tasks:
            if isinstance(t, str) and agent_name in t and '[√]' not in t:
                target = t
                break

    if not target:
        return None

    # 清理状态标记 [√] [→] [ ]
    clean = re.sub(r'\s*\[[√→ ]\]\s*', '', target).strip()

    # 去掉 agent 名前缀（如 "Knowledge_Base_Agent: 查询公司福利" → "查询公司福利"）
    for name in ['HR_Email_Agent', 'Week_Report_Agent', 'Knowledge_Base_Agent', 'Tool_Agent']:
        if clean.startswith(name):
            clean = clean[len(name):]
            break

    # 清掉 agent 名后残留的前导分隔符（中英文冒号、短横线、空格）
    clean = re.sub(r'^[\s:：\-—、,，。\.]+', '', clean).strip()

    return clean if clean else None


def extract_file_paths_from_state(state: dict) -> str:
    """从 state['messages'] 中提取用户上传的文件路径信息。

    后端 web/backend/main.py 会把上传文件路径注入到 user_text 中，期望格式：
        [用户上传了文件，已保存到本地临时目录]
        - filename：/path/to/file
        ...

    Tool_Agent 需要文件路径才能调用 read_file 工具，
    所以从原始 HumanMessage 中提取文件路径信息传入。

    兼容多种格式（防止 header/冒号写法微调导致路径丢失）：
      · header: 「[用户上传了文件」 或 「[用户上传了以下文件」 都识别
      · 分隔符: 全角「：」 或 半角「:」 都识别
      · 路径前缀: 「路径:」「path:」「绝对路径:」 等额外标签会被去掉
    """
    import re
    for msg in state.get('messages', []):
        content = getattr(msg, 'content', '') or ''
        # 同时识别「[用户上传了文件」和「[用户上传了以下文件」两种 header
        if '[用户上传了' in content and '文件' in content:
            lines = content.split('\n')
            file_lines = []
            for l in lines:
                s = l.strip()
                if not s.startswith('- '):
                    continue
                # 同时接受全角和半角冒号
                if '：' not in s and ':' not in s:
                    continue
                # 去掉常见的「路径: 」「path: 」等前缀标签，只保留「- filename：path」
                # 用正则把第一个冒号/全角冒号后面的内容当作路径
                # 同时如果冒号前有「(size) 路径」这种修饰，也清掉
                # 例："- test.txt (32 bytes) 路径: F:\\..." → "- test.txt：F:\\..."
                m = re.match(r'^-\s+(.+?)\s*(?:\([^)]*\)\s*)?(?:路径|path|绝对路径)?\s*[:：]\s*(.+)$', s)
                if m:
                    fname, fpath = m.group(1), m.group(2)
                    file_lines.append(f'- {fname}：{fpath.strip()}')
            if file_lines:
                return '\n'.join(file_lines)
    return ''


#-----------------------------------------------------------------------------------------------------
#简历类
class Resume(TypedDict):
    skills:list[str]  #技术栈
    years_of_experience:int  #几年工作经验
    degree:str #学历
    project_experience:str #项目经理
    job_intention:str #求职意向

#附件类
class Attachment(TypedDict):
    file_name:str #附件名
    file_path:str #附件路径

#邮件类
class Email(TypedDict):
    subject:str #主题
    sender_mail:str #发件人邮箱
    body:str #内容
    date:str #时间日期(IMAP 返回的 RFC2822 字符串,如 'Tue, 23 Jun 2026 19:53:29 +0800')
    attachment:Attachment #附件
    class_id:int #邮件分类(0：简历邮件；1：其他邮件；2：垃圾邮件)

#-----------------------------------------------------------------------------------------------------
#HREmail的state类
class HREmailState(TypedDict):
    messages:Annotated[list[BaseMessage],add_messages]
    emails:list[Email]
    match_results:list[dict]

#Supervisor的state类
class SupervisorState(TypedDict):
    messages:Annotated[list[BaseMessage],add_messages]
    next_agent:str
    tasks:list[str]
    finished_tasks:list[str]
    # 代码层任务流转用：子 agent 执行完后写入自己的名字，
    # update_tasks_node 读取它来决定把哪个 task 标记为完成
    last_executed_agent:str
    # 任务计划锁：False 时允许 supervisor LLM 重新规划 tasks；
    # 一旦 LLM 给出 tasks 就上锁为 True，避免后续轮次中 tasks 被清空后 LLM 又重新规划；
    # 每次用户新输入（on_message）由 web 层解锁为 False
    plan_locked:bool

# 知识库检索片段（retrieve_node 写入 / main_llm_node 读取，字段对齐 Milvus collection schema）
class RetrievedDoc(TypedDict):
    text: str               # chunk 原文
    doc_title: str          # 文档标题
    section: str            # 章节
    doc_type: str           # 文档类型（员工手册/HR政策/行政通知...）
    version: str            # 版本/期号
    updated_at: str         # 更新时间 ISO 格式
    chunk_index: int        # chunk 在原文中的顺序
    source_path: str        # 原始文件路径
    score: float            # rerank 分数（越高越相关）

#KnowledgeBase的state类
class KnowledgeBaseState(TypedDict):
    messages:Annotated[list[BaseMessage],add_messages]
    confidence:float
    retrieved_docs:list[RetrievedDoc]
    has_answer:bool

#ToolAgent的state类
class ToolAgentState(TypedDict):
    messages:Annotated[list[BaseMessage],add_messages]

#MeetingMinutesAgent的state类
class MeetingMinutesAgentState(TypedDict):
    messages:Annotated[list[BaseMessage],add_messages]

#-----------------------------------------------------------------------------------------------------
#supervisor的schema
class SupervisorSchema(BaseModel):
    content:str = Field(description='supervisor的思考和回答的内容')
    next_agent:Literal['HR_Email_Agent','Week_Report_Agent','Knowledge_Base_Agent','Tool_Agent','Meeting_Minutes_Agent','END'] = Field(
        description='下一个应该调用的子agent，只允许填入：\n'
        'HR_Email_Agent(当用户需要处理邮件、简历、岗位匹配、简历解析时选择)\n'
        'Week_Report_Agent（当用户需要生成周报、抽取周报待办事项、对接 OA 系统时选择）\n'
        'Knowledge_Base_Agent（当用户提出问题时，需要从企业知识库查找答案时选择）\n'
        'Tool_Agent（当用户的需要需要调用已有的工具来完成时选择）\n'
        'Meeting_Minutes_Agent（当用户的需要对会议内容进行总结，或会议纪要时选择）\n'
        'END（当用户的事情已全部处理完毕，或只是简单的日常寒暄时选择）'
    )
    tasks:list[str]=Field(description='存放待完成任务的分布执行的列表')
    finished_tasks:list[str]=Field(description='存放已经完成的任务事项，从tasks列表中移除并存放到此处的任务')

#邮件分类的schema
class mail_classify_schema(BaseModel):
    class_id:Literal[0, 1, 2] = Field(description='邮件类别（0：简历邮件；1：其他邮件；2：垃圾邮件），只用输出类别的值，不需要其他文字')

#简历解析的schema
class parse_schema(BaseModel):
    skills:list[str] = Field(description='解析的简历信息中提到自己的技能或技术栈，如python、java等')
    years_of_experience:int = Field(description='解析的简历信息中面试者有几年的工作经验，填入整型数字，三年就填入3') 
    degree:str = Field(description='解析的简历信息中面试者的学历，如大专、本科、硕士、博士等')
    project_experience:str = Field(description='解析的简历信息中面试者的项目经理的信息，比如做过什么项目，在其中担任什么角色等')
    job_intention:str = Field(description='面试者的求职意向，想要面试的岗位是哪个')

# 知识库检索片段 schema（LLM 输出时用，跟 retrieve_node 返回结构对齐）
class RetrievedDocSchema(BaseModel):
    text: str = Field(description='文档片段原文')
    doc_title: str = Field(description='文档标题')
    section: str = Field(description='章节/小节名称')
    doc_type: str = Field(description='文档类型，如 员工手册/HR政策/行政通知')
    version: str = Field(description='版本号或期号，如 V2.3 / 2024版 / 2024-08')
    updated_at: str = Field(description='更新时间，ISO 8601 格式，如 2024-03-15T00:00:00')
    chunk_index: int = Field(description='chunk 在原文中的顺序，整数')
    source_path: str = Field(description='原始文件路径')
    score: float = Field(description='rerank 分数（0.0-1.0，越高越相关）')

#知识库查询结果的schema
class knowledgebase_schema(BaseModel):
    message:str = Field(description='根据知识库查询的结果，回答的消息列表')
    confidence:float = Field(description='LLM 综合置信度（0.0-1.0）')
    retrieved_docs: list[RetrievedDocSchema] = Field(description='LLM 实际参考的检索片段列表（只能从输入 context 里选，不允许编造），按相关性降序')
    has_answer:bool = Field(description='表示是否从知识库中能找到答案')

#会议纪要的schema
class ActionItem(BaseModel):
    """待办事项（Action Item）。"""
    task:str = Field(description='任务内容（去口语化、简洁明确的书面表述）')
    owner:str = Field(description='负责人姓名；逐字稿识别不到则填"待分配"')
    deadline:str = Field(description='截止时间，如"2026-07-12"或"本周三"；识别不到则填"未明确"')

class DecisionItem(BaseModel):
    """决议事项。"""
    content:str = Field(description='会议最终达成的明确结论或决定（一句一条，必须能在逐字稿中找到依据）')

class meetingminutes_schema(BaseModel):
    """会议纪要。text_content 为完整结构化纪要正文（含六板块），其余字段为可被下游程序精确取用的结构化结果。"""
    text_content:str = Field(description='会议纪要的完整正文，使用【会议主题】【会议基本信息】【议题与讨论纪要】【决议事项】【待办事项】【遗留问题与下次议题】六个板块结构，要点用编号列表，待办用表格或编号。字符串内可含换行符')
    meeting_topic:str = Field(description='用一句话概括的本次会议主旨')
    meeting_type:str = Field(description='会议类型，如周会/项目评审/需求对齐/技术评审/复盘会等；无法判断则填"未明确"')
    participants:list[str] = Field(default_factory=list, description='可识别的与会发言人姓名列表；识别不到则填空列表')
    decisions:list[DecisionItem] = Field(default_factory=list, description='会议最终达成的明确决议列表；未形成决议则填空列表')
    action_items:list[ActionItem] = Field(default_factory=list, description='待办事项列表；无待办则填空列表')
    open_issues:list[str] = Field(default_factory=list, description='遗留问题/需后续讨论的事项列表；无则填空列表')
    has_meeting_content:bool = Field(description='表示逐字稿是否为有效会议内容。true=可正常生成纪要；false=逐字稿为空或非会议内容')

