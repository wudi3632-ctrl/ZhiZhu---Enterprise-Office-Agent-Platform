from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from define.define_state import SupervisorState, MeetingMinutesAgentState
from define.define_prompt import meeting_llm_prompt
from my_config import agent_config
from tools.MeetingMinutes_tools import tools
from utils.robustness import async_timeout

# 主控 LLM: 编排 audio_to_text + parse_text 两步。
# 用 mid_model 保证工具调用稳定(base/flash 对函数调用 + 长逐字稿作参数容易出错);
# 想省钱可改 agent_config.base_model_name, 但工具调用可靠性会下降。
main_llm = ChatOpenAI(
    model=agent_config.mid_model_name,
    api_key=agent_config.api_key,
    base_url=agent_config.base_url,
    temperature=agent_config.temperature,
    max_tokens=agent_config.max_tokens,
).bind_tools(tools)


def should_tools(meeting_state: MeetingMinutesAgentState):
    last_msg = meeting_state['messages'][-1]
    if hasattr(last_msg, 'tool_calls') and last_msg.tool_calls:
        return 'tools'
    return END


async def main_llm_node(meeting_state: MeetingMinutesAgentState):
    # 用完整历史(带 await), 否则工具结果回流后模型看不到, ReAct 循环断裂
    response = await main_llm.ainvoke(meeting_state['messages'])
    return {'messages': [response]}


async def execute(supervisor_state: SupervisorState) -> SupervisorState:
    """会议纪要子 agent 入口(带异常保护的 wrapper)。
    任何异常都被捕获, 返回带 sub_agent 标记的降级 AIMessage + last_executed_agent,
    让 supervisor 能继续任务流转而不是整个流程崩溃。"""
    try:
        return await _execute_impl(supervisor_state)
    except Exception as e:
        print(f"[Meeting_Minutes_Agent] execute 异常: {type(e).__name__}: {e}", flush=True)
        return {
            'messages': [AIMessage(
                content=f'⚠️ 会议纪要处理遇到问题（{type(e).__name__}），建议稍后重试。',
                additional_kwargs={'sub_agent': 'Meeting_Minutes_Agent'},
            )],
            'last_executed_agent': 'Meeting_Minutes_Agent',
        }


async def _execute_impl(supervisor_state: SupervisorState) -> SupervisorState:
    # 多任务场景: 优先从 tasks 中提取当前 agent 的专属任务描述。
    from define.define_state import extract_agent_task, extract_file_paths_from_state
    task_desc = extract_agent_task(supervisor_state, 'Meeting_Minutes_Agent')
    if task_desc:
        # 会议录音可能是用户上传的文件, 把注入的文件路径信息一并带上, 供 audio_to_text 使用
        file_info = extract_file_paths_from_state(supervisor_state)
        content = task_desc if not file_info else f"{task_desc}\n\n用户上传的文件：\n{file_info}"
        user_message = HumanMessage(content=content)
    else:
        # 兜底: 单任务/寒暄场景(tasks 为空), 倒序找最后一条 HumanMessage
        user_message = None
        for msg in reversed(supervisor_state['messages']):
            if isinstance(msg, HumanMessage):
                user_message = msg
                break
    if user_message is None:
        return {
            'messages': [AIMessage(content='⚠️ 未能识别用户问题，请重新描述您的需求。')],
            'last_executed_agent': 'Meeting_Minutes_Agent',
        }

    meeting_state = MeetingMinutesAgentState(
        messages=[
            SystemMessage(content=meeting_llm_prompt),
            user_message,
        ]
    )

    meeting_graph_builder = StateGraph(MeetingMinutesAgentState)
    meeting_graph_builder.add_node('main_llm', main_llm_node)
    meeting_graph_builder.add_node('tools', ToolNode(tools))
    meeting_graph_builder.add_edge(START, 'main_llm')
    meeting_graph_builder.add_conditional_edges('main_llm', should_tools)
    meeting_graph_builder.add_edge('tools', 'main_llm')   # ⭐ 工具结果回流 main_llm, 否则 ReAct 循环断裂
    meeting_graph = meeting_graph_builder.compile()

    response = await async_timeout(
        meeting_graph.ainvoke(meeting_state),
        agent_config.timeout_config.sub_llm_timeout,
    )

    # 只回传最终 AIMessage(跳过工具调用中间产物), 带 sub_agent 标记供 supervisor 多任务拼装。
    final_ai = None
    for msg in reversed(response['messages']):
        if isinstance(msg, AIMessage):
            final_ai = msg
            break
    if final_ai is None:
        final_ai = AIMessage(content='⚠️ 会议纪要智能体未生成回复')

    return {
        'messages': [AIMessage(
            content=final_ai.content if isinstance(final_ai.content, str) else str(final_ai.content),
            additional_kwargs={'sub_agent': 'Meeting_Minutes_Agent'},
        )],
        'last_executed_agent': 'Meeting_Minutes_Agent',
    }
