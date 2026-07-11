from typing import Literal
from urllib import response
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from my_config import agent_config
from define.define_state import KnowledgeBaseState, SupervisorState, knowledgebase_schema
from define.define_prompt import knowledgebase_llm_prompt
import numpy as np
import json
import re
import os
from utils.robustness import async_timeout

# ⚠️ 不再使用 with_structured_output()：
#    小模型（如 glm-4-flash）常把 JSON 包在 ```json ... ``` 代码块里，
#    with_structured_output 的内部 parser 无法处理围栏，直接抛 ValidationError。
#    改用裸 LLM + 手动 JSON 解析（见 _strip_markdown_fences / _invoke_kb_llm）。
main_llm = ChatOpenAI(
    model = agent_config.base_model_name,
    api_key = agent_config.api_key,
    base_url = agent_config.base_url,
    temperature = agent_config.temperature,
    max_tokens=agent_config.max_tokens,
)

# ---------- JSON 解析工具（替代 with_structured_output） ----------

_FENCE_PATTERN = re.compile(r'```(?:json)?\s*\n?(.*?)\n?```', re.DOTALL)

def _strip_markdown_fences(text: str) -> str:
    """从 LLM 输出中提取 JSON 文本。

    小模型常把 JSON 包在 ```json ... ``` 围栏里，直接 json.loads 会失败。
    先匹配围栏，失败再退回「第一个 { 到最后一个 }」的裸提取。
    """
    matches = _FENCE_PATTERN.findall(text)
    if matches:
        # 取最后一个围栏内容（LLM 可能在解释后附上最终 JSON）
        return matches[-1].strip()
    first_brace = text.find('{')
    last_brace = text.rfind('}')
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        return text[first_brace:last_brace + 1]
    return text.strip()

async def _invoke_kb_llm(messages):
    """调用 LLM 并解析为 knowledgebase_schema 实例（带解析重试）。

    替代 with_structured_output：手动剥离 markdown 围栏 + json.loads +
    pydantic 校验。解析失败时追加「纠正指令」让 LLM 重新输出纯 JSON，
    最多重试 2 次。仍失败则抛 ValueError，由外层 execute() 的 try-except 兜底。
    """
    max_parse_retries = 2
    last_error = None
    raw_text = ''
    current_messages = list(messages)

    for attempt in range(max_parse_retries + 1):
        if attempt > 0:
            # 重试：追加纠正指令，要求 LLM 只输出纯 JSON
            current_messages = current_messages + [HumanMessage(
                content='上一条输出格式错误（无法解析为 JSON）。请只输出纯 JSON 对象，'
                        '不要包裹在 ```json``` 代码块中，不要有任何解释性文字或前后缀。'
            )]
        response = await main_llm.ainvoke(current_messages)
        raw_text = response.content if isinstance(response.content, str) else str(response.content)
        try:
            json_str = _strip_markdown_fences(raw_text)
            data = json.loads(json_str)
            return knowledgebase_schema.model_validate(data)
        except (json.JSONDecodeError, ValueError) as e:
            last_error = e
            print(f"[Knowledge_Base_Agent] JSON 解析第 {attempt+1} 次失败: "
                  f"{type(e).__name__}: {str(e)[:100]}", flush=True)
            print(f"[Knowledge_Base_Agent] 原始输出前 200 字符: {raw_text[:200]!r}", flush=True)

    raise ValueError(
        f'LLM 输出无法解析为 JSON（重试 {max_parse_retries} 次后失败）: {last_error}'
    )

# ─────────────────────────────────────────────
# 使用预加载的模型（在 backend 启动时加载）
# ─────────────────────────────────────────────
def _get_models():
    """从模型缓存获取预加载的模型"""
    # 导入 sys 并添加 backend/core 路径
    import sys
    backend_core_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../backend/core"))
    if backend_core_dir not in sys.path:
        sys.path.insert(0, backend_core_dir)

    from model_cache import get_embedding_function, get_reranker, get_db_client
    return (
        get_embedding_function(),
        get_reranker(),
        get_db_client()
    )

def retrieve_node(knowledgebase_state:KnowledgeBaseState)->KnowledgeBaseState:
    try:
        # 获取预加载的模型
        embedding_function, reranker, db_client = _get_models()

        query_text = knowledgebase_state['messages'][-1].content
        vector_query = embedding_function._encode_query(query_text)
        query_results = db_client.search(
            collection_name='knowledge_base',
            data = [np.float32(vector_query)],
            limit=15, #召回15条
            output_fields=['text','doc_title','section','doc_type','version','updated_at','chunk_index','source_path']
        )
        hits = query_results[0]
        if not hits:
            return {'retrieved_docs': []}

        pairs = [(query_text, h['entity']['text']) for h in hits]
        scores = reranker.predict(pairs)

        candidates = []
        for hit, score in zip(query_results[0], scores):
            ent = hit['entity']
            candidates.append({
                'text':         ent['text'],
                'doc_title':    ent['doc_title'],
                'section':      ent['section'],
                'doc_type':     ent['doc_type'],
                'version':      ent['version'],
                'updated_at':   ent['updated_at'],
                'chunk_index':  ent['chunk_index'],
                'source_path':  ent['source_path'],
                'score':        float(score),
            })
        candidates.sort(key=lambda x: x['score'], reverse=True)
        return {'retrieved_docs': candidates[:3]}    # ← 切 top_3
    except Exception as e:
        print(f"[retrieve_node] 向量检索失败，降级返回空结果: {type(e).__name__}: {e}", flush=True)
        return {'retrieved_docs': []}  # 让 LLM 回答"知识库未找到相关信息"

async def main_llm_node(knowledgebase_state:KnowledgeBaseState)->KnowledgeBaseState:
    messages = knowledgebase_state['messages']
    retrieved_docs = knowledgebase_state['retrieved_docs']

    # 1. 把检索片段拼成 context 文本喂给 LLM
    context_parts = []
    for i, doc in enumerate(retrieved_docs, 1):
        context_parts.append(
            f"[{i}] 《{doc['doc_title']}》{doc['section']}\n{doc['text']}"
        )
    context = '\n\n'.join(context_parts)

    # 2. 构造 LLM 输入：SystemMessage + 增强后的 HumanMessage
    #    （retrieve_node 把检索结果写进了 state['retrieved_docs']，
    #     但 LLM 只认 messages 文本，必须手动拼接）
    system_msg = messages[0]                 # knowledgebase_llm_prompt
    user_question = messages[-1].content     # 用户原始问题
    augmented_msg = HumanMessage(
        content=f"用户问题：{user_question}\n\n检索到的文档片段：\n{context}"
    )
    full_messages = [system_msg, augmented_msg]

    # 3. 调 LLM 并手动解析 JSON（替代 with_structured_output，
    #    避免 base_model 包裹 ```json``` 围栏导致的 ValidationError）
    response = await _invoke_kb_llm(full_messages)

    # 4. 返回时用属性访问；retrieved_docs 是 list[RetrievedDocSchema]，
    #    用 model_dump() 转回 dict 以匹配 state 的 RetrievedDoc TypedDict
    return {
        'messages': [AIMessage(content=response.message)],
        'confidence': response.confidence,
        'retrieved_docs': [doc.model_dump() for doc in response.retrieved_docs],
        'has_answer': response.has_answer,
    }

async def execute(supervisor_state:SupervisorState)->SupervisorState:
    """知识库子 agent 入口（带异常保护的 wrapper）。

    任何异常（向量检索失败、LLM 超时等）都被捕获，
    返回带 sub_agent 标记的降级 AIMessage + last_executed_agent，
    让 supervisor 能继续任务流转而不是整个流程崩溃。
    """
    try:
        return await _execute_impl(supervisor_state)
    except Exception as e:
        print(f"[Knowledge_Base_Agent] execute 异常: {type(e).__name__}: {e}", flush=True)
        return {
            'messages': [AIMessage(
                content=f'⚠️ 知识库查询遇到问题（{type(e).__name__}），建议稍后重试。',
                additional_kwargs={'sub_agent': 'Knowledge_Base_Agent'},
            )],
            'last_executed_agent': 'Knowledge_Base_Agent',
        }


async def _execute_impl(supervisor_state:SupervisorState)->SupervisorState:
    # 多任务场景：优先从 tasks 中提取当前 agent 的专属任务描述。
    # 旧版直接倒序找最后一条 HumanMessage，但那条是用户的「复合请求」
    # （如"读邮件+查福利+读文件"），KB agent 拿混合 query 做向量检索会导致
    # recall 偏差 + LLM 判 has_answer=false。
    from define.define_state import extract_agent_task
    task_desc = extract_agent_task(supervisor_state, 'Knowledge_Base_Agent')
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
            'last_executed_agent': 'Knowledge_Base_Agent',
        }

    knowledgebase_state = KnowledgeBaseState(
        messages=[
            SystemMessage(content=knowledgebase_llm_prompt),
            user_message,
        ],
        confidence=0.0,
        retrieved_docs=[],
        has_answer=False
    )
    knowledgebase_graph_builder = StateGraph(KnowledgeBaseState)
    
    knowledgebase_graph_builder.add_node('retrieve',retrieve_node)
    knowledgebase_graph_builder.add_node('main_llm',main_llm_node)

    knowledgebase_graph_builder.add_edge(START,'retrieve')
    knowledgebase_graph_builder.add_edge('retrieve','main_llm')
    knowledgebase_graph_builder.add_edge('main_llm',END)

    knowledgebase_graph = knowledgebase_graph_builder.compile()

    knowledgebase_state = await async_timeout(
        knowledgebase_graph.ainvoke(knowledgebase_state),
        agent_config.timeout_config.sub_llm_timeout
    )
    # 重要：不要返回 'tasks' / 'finished_tasks'，否则会用空列表覆盖 state，
    # 让 supervisor 之前规划好的任务列表全部丢失。
    # next_agent 也不要返回空字符串，让上一个 supervisor 决策保留到 update_tasks 处理。
    # messages 只回传 KB 的最终答案 AIMessage，避免把内部 SystemMessage / 重复的
    # user / supervisor 消息泄漏回 supervisor state 污染上下文。
    #
    # ⭐ additional_kwargs={'sub_agent': ...} 标记：让 supervisor 在多任务最终回复时
    # 能从 messages 中精准找到本 agent 的详细输出，用于代码层拼装最终回复
    # （绕过 LLM 的自然压缩倾向，保留完整细节）。
    last_msg = knowledgebase_state['messages'][-1]
    return {
        'messages': [AIMessage(
            content=last_msg.content if isinstance(last_msg.content, str) else str(last_msg.content),
            additional_kwargs={'sub_agent': 'Knowledge_Base_Agent'},
        )],
        'last_executed_agent': 'Knowledge_Base_Agent',
    }

