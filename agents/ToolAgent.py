
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from define.define_state import SupervisorState, ToolAgentState
from define.define_prompt import tool_llm_prompt
from my_config import agent_config
from tools.ToolAgent_tools import tools
from utils.robustness import async_timeout

main_llm = ChatOpenAI(
    model=agent_config.mid_model_name,
    base_url=agent_config.base_url,
    api_key=agent_config.api_key,
    temperature=agent_config.temperature,
    max_tokens=agent_config.max_tokens,
).bind_tools(tools)

def should_tools(tool_agent_state:ToolAgentState):
    last_msg = tool_agent_state['messages'][-1]
    if hasattr(last_msg,'tool_calls') and last_msg.tool_calls:
        return 'tools'
    return END

async def main_llm_node(tool_agent_state:ToolAgentState)->ToolAgentState:
    response = await main_llm.ainvoke(tool_agent_state['messages'])
    return {'messages':[response]}


async def execute(supervisor_state:SupervisorState)->SupervisorState:
    """工具子 agent 入口（带异常保护的 wrapper）。

    任何异常（LLM 超时、工具调用失败等）都被捕获，
    返回带 sub_agent 标记的降级 AIMessage + last_executed_agent，
    让 supervisor 能继续任务流转而不是整个流程崩溃。
    """
    try:
        return await _execute_impl(supervisor_state)
    except Exception as e:
        print(f"[ToolAgent] execute 异常: {type(e).__name__}: {e}", flush=True)
        return {
            'messages': [AIMessage(
                content=f'⚠️ 工具调用遇到问题（{type(e).__name__}），建议稍后重试。',
                additional_kwargs={'sub_agent': 'Tool_Agent'},
            )],
            'last_executed_agent': 'Tool_Agent',
        }


async def _execute_impl(supervisor_state:SupervisorState)->SupervisorState:
    # 多任务场景：优先从 tasks 中提取当前 agent 的专属任务描述。
    # 旧版直接倒序找最后一条 HumanMessage，但那条是用户的「复合请求」
    # （如"读邮件+查福利+读文件"），Tool agent 看到不属于自己的任务
    # 会困惑（如看到"读邮件"就说"我无法调用 HR 工具"）。
    from define.define_state import extract_agent_task, extract_file_paths_from_state
    task_desc = extract_agent_task(supervisor_state, 'Tool_Agent')
    if task_desc:
        # Tool agent 可能需要文件路径（app.py 注入到原始消息中）
        file_info = extract_file_paths_from_state(supervisor_state)
        content = task_desc
        if file_info:
            content = f"{task_desc}\n\n用户上传的文件：\n{file_info}"
        user_message = HumanMessage(content=content)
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
            'last_executed_agent': 'Tool_Agent',
        }
    tool_agent_state = ToolAgentState(
        messages=[
            SystemMessage(content=tool_llm_prompt),
            user_message,
        ]
    )

    tool_agent_graph_builder = StateGraph(ToolAgentState)
    tool_agent_graph_builder.add_node('main_llm_node',main_llm_node)
    tool_agent_graph_builder.add_node('tools',ToolNode(tools))

    tool_agent_graph_builder.add_edge(START,'main_llm_node')
    tool_agent_graph_builder.add_conditional_edges('main_llm_node',should_tools)
    tool_agent_graph_builder.add_edge('tools','main_llm_node')

    tool_agent_graph = tool_agent_graph_builder.compile()

    response = await async_timeout(
        tool_agent_graph.ainvoke(tool_agent_state),
        agent_config.timeout_config.sub_llm_timeout
    )

    # 重要：只回传最终的 AIMessage（跳过工具调用中间产物），
    # 否则 SystemMessage(tool_llm_prompt) / ToolMessage 等会污染 supervisor state。
    # 同时必须带 last_executed_agent='Tool_Agent'，让 update_tasks_node 能迁移任务。
    #
    # ⭐ additional_kwargs={'sub_agent': ...} 标记：让 supervisor 在多任务最终回复时
    # 能从 messages 中精准找到本 agent 的详细输出，用于代码层拼装最终回复
    # （绕过 LLM 的自然压缩倾向，保留完整细节）。
    final_ai = None
    for msg in reversed(response['messages']):
        if isinstance(msg, AIMessage):
            final_ai = msg
            break
    if final_ai is None:
        final_ai = AIMessage(content='⚠️ ToolAgent 未生成回复')

    return {
        'messages': [AIMessage(
            content=final_ai.content if isinstance(final_ai.content, str) else str(final_ai.content),
            additional_kwargs={'sub_agent': 'Tool_Agent'},
        )],
        'last_executed_agent': 'Tool_Agent',
    }