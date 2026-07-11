from langgraph.graph import START,END,StateGraph
from langchain_core.messages import AIMessage,HumanMessage,SystemMessage,BaseMessage
from langchain_openai import ChatOpenAI
from langgraph.prebuilt.tool_node import ToolNode
from my_config import agent_config
from define.define_state import SupervisorState, HREmailState
from define.define_prompt import main_llm_prompt
from tools.HR_Email_tools import tools
from utils.robustness import async_timeout



#llm定义
main_llm = ChatOpenAI(
    model = agent_config.high_model_name,
    api_key= agent_config.api_key,
    base_url= agent_config.base_url,
    temperature= agent_config.temperature,
    max_tokens=agent_config.max_tokens,
).bind_tools(tools)


async def hr_email_main_llm_node(hr_email_state:HREmailState):
    messages = hr_email_state['messages']
    response = await main_llm.ainvoke(messages)
    return {'messages':[response], 'emails':hr_email_state['emails']}

async def should_tools(hr_email_state:HREmailState):
    last_msg = hr_email_state['messages'][-1]
    if hasattr(last_msg,'tool_calls') and last_msg.tool_calls:
        return 'tools'
    return END

async def execute(supervisor_state:SupervisorState)->SupervisorState:
    """HR 邮件子 agent 入口（带异常保护的 wrapper）。

    任何异常（LLM 超时、工具失败、IMAP 错误等）都被捕获，
    返回带 sub_agent 标记的降级 AIMessage + last_executed_agent，
    让 supervisor 能继续任务流转而不是整个流程崩溃。
    """
    try:
        return await _execute_impl(supervisor_state)
    except Exception as e:
        print(f"[HR_Email_Agent] execute 异常: {type(e).__name__}: {e}", flush=True)
        return {
            'messages': [AIMessage(
                content=f'⚠️ 邮件处理遇到问题（{type(e).__name__}），建议稍后重试。',
                additional_kwargs={'sub_agent': 'HR_Email_Agent'},
            )],
            'last_executed_agent': 'HR_Email_Agent',
        }


async def _execute_impl(supervisor_state:SupervisorState)->SupervisorState:
    # 多任务场景：优先从 tasks 中提取当前 agent 的专属任务描述。
    # 旧版取 messages[-1]/messages[-2]，多任务时 messages[-2] 是用户的「复合请求」
    # （如"读邮件+查福利+读文件"），HR LLM 看到不属于邮件的任务会混淆。
    # 同时修复旧版 line 40 把 AIMessage.content（字符串）直接塞进 messages 的类型 bug。
    from define.define_state import extract_agent_task
    task_desc = extract_agent_task(supervisor_state, 'HR_Email_Agent')
    if task_desc:
        user_message = HumanMessage(content=task_desc)
    else:
        # 兜底：单任务/寒暄场景（tasks 为空），倒序找最后一条 HumanMessage
        user_message = None
        for msg in reversed(supervisor_state['messages']):
            if isinstance(msg, HumanMessage):
                user_message = msg
                break
    if user_message is None:
        return {
            'messages': [AIMessage(content='⚠️ 未能识别用户问题，请重新描述您的需求。')],
            'last_executed_agent': 'HR_Email_Agent',
        }

    hr_email_state = HREmailState(
        messages=[
            SystemMessage(content=main_llm_prompt),
            user_message,
        ],
        emails=[]
    )

    hr_email_graph_builder = StateGraph(HREmailState)
    hr_email_graph_builder.add_node('main_llm',hr_email_main_llm_node)
    hr_email_graph_builder.add_node('tools',ToolNode(tools))

    hr_email_graph_builder.add_conditional_edges('main_llm',should_tools)
    hr_email_graph_builder.add_edge('tools','main_llm')
    hr_email_graph_builder.add_edge(START,'main_llm')
    hr_email_graph = hr_email_graph_builder.compile()

    hr_email_state = await async_timeout(
        hr_email_graph.ainvoke(hr_email_state),
        agent_config.timeout_config.sub_llm_timeout
    )
    # 重要：不要返回 'tasks' / 'finished_tasks'，否则会用空列表覆盖 state，
    # 让 supervisor 之前规划好的任务列表全部丢失。
    # next_agent 也不要返回空字符串，让上一个 supervisor 决策保留到 update_tasks 处理。
    #
    # ⭐ messages 只回传一条格式化后的 AIMessage（带 sub_agent 标记）：
    #   1) 避免把 HR 子图内部的 SystemMessage / HumanMessage / ToolMessage 泄漏回
    #      supervisor state 污染上下文（旧版直接返回 hr_email_state['messages'] 全量）
    #   2) HR 的 main_llm 最终输出通常只是「读取并分类完成!」之类的短话，不含分类细节。
    #      这里从 state.emails / state.match_results 提取结构化数据格式化成详细文本，
    #      让 supervisor 在多任务最终回复时能看到每封邮件的分类结果和匹配得分。
    #   3) additional_kwargs={'sub_agent': ...} 标记供 supervisor 代码层拼装最终回复用。
    final_text = _format_hr_results(hr_email_state)
    return {
        'messages': [AIMessage(
            content=final_text,
            additional_kwargs={'sub_agent': 'HR_Email_Agent'},
        )],
        'last_executed_agent': 'HR_Email_Agent',
    }


def _format_hr_results(hr_email_state: HREmailState) -> str:
    """把 HR 子图执行后的 state 格式化成包含完整细节的文本。

    HR 工具链返回的 AIMessage 只有「读取并分类完成!」这类短摘要，
    但真正的分类细节在 state['emails']、匹配结果在 state['match_results']。
    本函数把这些结构化数据格式化成人类可读的详细文本，
    让 supervisor 能在多任务最终回复中引用具体分类/匹配结果。

    Returns:
        str: 格式化后的详细结果文本。若无结构化数据，回退到子图最后一条 AIMessage。
    """
    emails = hr_email_state.get('emails', []) or []
    match_results = hr_email_state.get('match_results', []) or []

    parts = []

    # 1. 邮件分类详情
    if emails:
        class_names = {0: '简历邮件', 1: '其他邮件', 2: '垃圾邮件'}
        email_lines = []
        for i, e in enumerate(emails, 1):
            cls = class_names.get(e.get('class_id'), '未知')
            subject = (e.get('subject') or '(无主题)')[:40]
            sender = e.get('sender_mail') or '(未知发件人)'
            email_lines.append(f"  {i}. 《{subject}》 发件人：{sender} → {cls}")
        parts.append(f"邮件分类（共 {len(emails)} 封）：\n" + "\n".join(email_lines))

    # 2. 简历匹配详情（parse_resume_and_RAG_search 工具产生）
    if match_results:
        match_lines = []
        for m in match_results:
            sender = m.get('sender', '?')
            intention = m.get('job_intention', '?')
            matches = m.get('matches') or []
            if matches:
                top = matches[0]
                match_lines.append(
                    f"  · {sender}（求职：{intention}）"
                    f"→ 最佳匹配：{top.get('job_title', '?')}（{top.get('department', '?')}），"
                    f"得分 {top.get('score', '?')}"
                )
            else:
                match_lines.append(f"  · {sender}（求职：{intention}）→ 无匹配岗位")
        parts.append(f"简历匹配（共 {len(match_results)} 封）：\n" + "\n".join(match_lines))

    # 3. 无结构化数据 → 回退到子图最后一条 AIMessage（避免输出空文本）
    if not parts:
        for msg in reversed(hr_email_state.get('messages', [])):
            if isinstance(msg, AIMessage) and not getattr(msg, 'tool_calls', None):
                return msg.content or 'HR 邮件处理完成'
        return 'HR 邮件处理完成'

    return "\n".join(parts)



