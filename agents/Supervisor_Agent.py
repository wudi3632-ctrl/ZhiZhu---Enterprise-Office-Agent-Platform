from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, RemoveMessage
from langgraph.graph import StateGraph,START,END
from langchain_openai import ChatOpenAI
from my_config import agent_config
import asyncio,os,time,json,re
from HR_Email_Agent import execute as hr_email_agent_node
from Knowledge_Base_Agent import execute as knowledge_base_agent_node
from Meeting_Minutes_Agent import execute as meeting_minutes_agent_node
from ToolAgent import execute as tool_agent_node
from define.define_state import SupervisorState, SupervisorSchema
from define.define_prompt import supervisor_prompt
from utils.robustness import run_with_timeout_and_retry, async_timeout, RetryError

supervisor_llm = ChatOpenAI(
    model= agent_config.high_model_name,
    api_key=agent_config.api_key,
    base_url=agent_config.base_url,
    temperature=agent_config.temperature,
    max_tokens=agent_config.max_tokens,
)

normal_llm = ChatOpenAI(
    model= agent_config.base_model_name,
    api_key=agent_config.api_key,
    base_url=agent_config.base_url,
    temperature=agent_config.temperature,
    max_tokens=agent_config.max_tokens,
)



supervisor = supervisor_llm.with_structured_output(SupervisorSchema,method='json_mode')


# ─────────────────────────────────────────────
# JSON 健壮解析辅助（应对 GLM 弱模型无法稳定输出 json_mode 结构化 JSON）
# ─────────────────────────────────────────────
def _extract_json(text: str) -> str:
    """从模型输出中提取 JSON 字符串。
    兼容：纯 JSON、```json 包裹、``` 包裹、JSON 前后混有解释文字。
    """
    text = text.strip()
    # 1) 纯 JSON（直接以 { 开头）
    if text.startswith('{'):
        # 找到最后一个 } 的位置
        depth = 0
        end_idx = -1
        for i, ch in enumerate(text):
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    end_idx = i
                    break
        if end_idx > 0:
            return text[:end_idx + 1]
        return text  # 没找到闭合括号，返回原文让 json.loads 报错
    # 2) ```json ... ``` 包裹
    if '```json' in text:
        start = text.index('```json') + 7
        end = text.find('```', start)
        if end > start:
            return text[start:end].strip()
    # 3) ``` ... ``` 包裹
    if '```' in text:
        start = text.index('```') + 3
        end = text.find('```', start)
        if end > start:
            return text[start:end].strip()
    # 4) 尝试找第一个 { 到最后一个 }
    first = text.find('{')
    last = text.rfind('}')
    if first >= 0 and last > first:
        return text[first:last + 1]
    return ''


def _keyword_route(user_msg: str) -> str:
    """关键词路由兜底：当所有 LLM 解析都失败时，用关键词匹配决定下一个 agent。
    返回 agent 名或 'END'。
    """
    msg = (user_msg or '').lower()
    if any(k in msg for k in ['邮件', '简历', '岗位', 'mail', 'email', '应聘']):
        return 'HR_Email_Agent'
    if any(k in msg for k in ['周报', '报告', '总结']):
        return 'Week_Report_Agent'
    if any(k in msg for k in ['知识库', '制度', '政策', '年假', '考勤', '报销', '入职', '规定']):
        return 'Knowledge_Base_Agent'
    if any(k in msg for k in ['文件', '读取', '写入', '保存', '搜索', '联网', '查找']):
        return 'Tool_Agent'
    return 'END'


def _mark_in_progress(tasks: list, next_agent: str) -> list:
    """在 tasks 中标记「进行中」的任务（动态 UI 三态可视化用）。

    三态标记约定：
      · [√]  已完成（finished_tasks 里，由 update_tasks_node 写入）
      · [→]  进行中（supervisor 决定路由后、子 agent 执行完前）
      · [ ]  待执行（默认状态）

    行为：
      · next_agent 是某个子 agent → 把 tasks 中第一个含该 agent 名的任务
        标记为 [→]，其余任务上的 [→] 清回 [ ]
      · next_agent == 'END' 或空 → 清除所有 [→]（没有任务正在进行）
      · 已带 [√] 的任务不会被改成 [→]（它是已完成的，不应回退）
    """
    if not tasks:
        return tasks

    # 标准化：先清掉所有旧的 [→] → [ ]
    cleaned = []
    for t in tasks:
        if '[→]' in t:
            t = t.replace('[→]', '[ ]')
        cleaned.append(t)

    # next_agent 无效 → 直接返回清理后的列表
    if not next_agent or next_agent == 'END':
        return cleaned

    # 找到匹配 next_agent 的第一个任务，标记 [→]
    result = []
    marked = False
    for t in cleaned:
        if not marked and next_agent in t and '[√]' not in t:
            # 把 [ ] 改成 [→]
            if '[ ]' in t:
                t = t.replace('[ ]', '[→]')
            else:
                # 任务描述末尾没带标记，补一个
                t = t.rstrip() + ' [→]'
            marked = True
        result.append(t)
    return result


#node节点定义
async def supervisor_node(state:SupervisorState):
    """supervisor 节点：LLM 输出路由决策 + content 回答。

    任务列表保护策略（代码层保证 tasks 不被 LLM 随意修改）：
      · state['plan_locked']==False → 允许 LLM 规划 tasks（首次输入 / 上一轮全做完后的新输入）
        · 若 LLM 给出非空 tasks，则规划成功后上锁为 True，避免后续重复规划
        · 若 LLM 给出空 tasks（寒暄 / 咨询），保持未上锁状态
      · state['plan_locked']==True → 保留现有 tasks，忽略 LLM 这次输出的 tasks 字段
        · 即使 update_tasks_node 把 tasks 全部迁移完变成 []，也不会触发 LLM 重新规划
        · 安全阀：若已上锁且 tasks 已空、但 LLM 仍想调子 agent（next_agent≠END），
          强制改为 END，防止无任务状态下反复调子 agent
      · finished_tasks 永远以 state 中已有的为准，LLM 不能直接修改
        （真正的「完成迁移」由 update_tasks_node 在子 agent 执行后做）
    """
    t0 = time.time()
    try:
        messages = state['messages']

        # ────────────────────────────────────────────────────────────
        # 路由决策始终交给 LLM 推理（不用代码路由兜底）
        # ────────────────────────────────────────────────────────────
        # 早期版本曾用「plan_locked=True 时跳过 LLM、靠代码从 tasks[0] 解析 agent 名」
        # 的快速路径来降低延迟，但纯代码路由无法理解上下文语义，会出现：
        #   · 任务描述里没带标准 agent 名时路由到错误节点
        #   · 子 agent 执行部分失败时，代码仍按原计划往下一步推
        #   · 多 agent 协作时的动态调整（跳过/重试/提前 END）无法表达
        # 现在改为：每次进入 supervisor_node 都调 LLM 做路由推理。
        # 延迟通过下面的 HISTORY_WINDOW 截断 + MAX_MSG_CHARS 截断控制，
        # 既保证路由质量，又避免输入 token 爆炸。

        # 多轮对话后 messages 会越来越长，需要截断控制输入 token。
        # 但截断太激进会导致 supervisor 丢失上下文，在长对话中出现：
        #   · 答非所问（忘了用户前面问过什么）
        #   · 回复被截断（上下文不足以让模型完整推理生成）
        # HISTORY_WINDOW=20：覆盖大部分多轮对话场景，兼顾上下文和延迟。
        HISTORY_WINDOW = 20
        if len(messages) > HISTORY_WINDOW + 1:
            sys_msgs = [m for m in messages if isinstance(m, SystemMessage)]
            non_sys   = [m for m in messages if not isinstance(m, SystemMessage)]
            llm_messages = sys_msgs + non_sys[-HISTORY_WINDOW:]
        else:
            llm_messages = messages

        # ── 截断超长消息，防止单条消息 token 爆炸 ──
        # 子 agent（如 read_file 读大文件）返回的内容可能很长，
        # 截断到 8000 字符（~2000 token）保留足够细节又避免单条消息过长。
        MAX_MSG_CHARS = 8000
        def _truncate_content(msg):
            if isinstance(msg, SystemMessage):
                return msg  # supervisor_prompt 不截断
            c = getattr(msg, 'content', '')
            if not isinstance(c, str) or len(c) <= MAX_MSG_CHARS:
                return msg
            truncated = c[:MAX_MSG_CHARS] + f'\n...(已截断，原始 {len(c)} 字符)'
            if isinstance(msg, HumanMessage):
                return HumanMessage(content=truncated)
            if isinstance(msg, AIMessage):
                return AIMessage(content=truncated)
            return msg
        llm_messages = [_truncate_content(m) for m in llm_messages]

        # ── 健壮的 LLM 调用：三层兜底防止 json_mode 失败导致崩溃 ──
        # 第1层：json_mode 结构化输出（首选，但弱模型可能失败）
        # 第2层：裸调 LLM + 手动 JSON 提取（兼容 markdown 包裹 / 混杂文本）
        # 第3层：关键词路由（完全不依赖 LLM 输出格式）
        from types import SimpleNamespace
        try:
            # 第1层：结构化输出 + 超时 + 1次重试（应对偶发网络抖动）
            # 重试失败/超时都会抛异常，被下面 except 捕获进入第2层
            result = await run_with_timeout_and_retry(
                lambda: supervisor.ainvoke(llm_messages),
                max_attempts=2,  # 1 次重试；API 整体挂掉时不浪费时间
                timeout_seconds=agent_config.timeout_config.llm_timeout,
                initial_delay=agent_config.retry_config.llm_retry_delay,
                backoff_factor=agent_config.retry_config.llm_backoff_factor,
                max_delay=agent_config.retry_config.max_delay,
            )
        except Exception as struct_err:
            print(f"[结构化输出失败] {struct_err}，尝试裸 LLM + 手动解析", flush=True)
            try:
                # 第2层：裸 LLM 只加超时，不重试
                # （第1层已重试过，同 API 再重试意义不大，快速失败进第3层）
                raw_resp = await async_timeout(
                    supervisor_llm.ainvoke(llm_messages),
                    agent_config.timeout_config.llm_timeout
                )
                raw_text = (raw_resp.content or '').strip()
                json_str = _extract_json(raw_text)
                data = json.loads(json_str) if json_str else {}
                result = SimpleNamespace(
                    content=data.get('content', raw_text[:200]),
                    next_agent=data.get('next_agent', 'END'),
                    tasks=data.get('tasks', []),
                )
                print(f"[裸 LLM 解析成功] next_agent={result.next_agent} | tasks={len(result.tasks)}",
                      flush=True)
            except Exception as raw_err:
                print(f"[裸 LLM 也失败] {raw_err}，使用关键词路由兜底", flush=True)
                user_msg = ''
                for m in reversed(messages):
                    if isinstance(m, HumanMessage):
                        user_msg = m.content
                        break
                result = SimpleNamespace(
                    content='抱歉，处理时遇到问题，正在为您转接。',
                    next_agent=_keyword_route(user_msg),
                    tasks=[],
                )
        t1 = time.time()

        content = (result.content or '').strip()

        # 兜底1：glm 在 json_mode 下偶尔把整个 JSON 塞进 content 字段
        # 现象：content = '{"content":"好的...","next_agent":"...","tasks":[...]}'
        # 需要：解析出真正的 content 文本，否则 stream_handler 会把它当路由 JSON 渲染
        if content.startswith('{') and 'next_agent' in content:
            try:
                inner = json.loads(content)
                if isinstance(inner, dict) and 'content' in inner:
                    real_content = (inner.get('content') or '').strip()
                    print(f"[兜底] supervisor content 是嵌套 JSON，已解析出真正 content：{real_content[:80]}",
                          flush=True)
                    content = real_content
            except json.JSONDecodeError:
                pass

        if not content:
            # glm-4.7 在 json_mode 下偶尔输出空 content，做工程兜底
            content = _fallback_supervisor_content(messages, result.next_agent, state.get('finished_tasks', []))
            print(f"[兜底] supervisor content 为空，使用兜底：{content[:80]}",
                  flush=True)

        # ── 任务列表保护（基于 plan_locked） ──
        existing_tasks = list(state.get('tasks', []))
        existing_finished = list(state.get('finished_tasks', []))
        plan_locked = bool(state.get('plan_locked', False))
        # tasks 已空时降级解锁：让 LLM 为用户新需求重新规划 tasks，
        # 避免「任务全做完后 plan_locked 恒为 True」导致新需求被安全阀卡死。
        #
        # ⚠️ 关键修复：只在 messages[-1] 是 HumanMessage（用户新输入）时降级！
        # 若降级条件只看 tasks 为空，会在「同一轮任务全做完后回流到 supervisor」时
        # 错误降级 → LLM 看到 messages 里的历史任务描述，重新规划已完成的任务 →
        # finished_tasks 被 L299 的 `if not plan_locked and new_plan_locked: new_finished=[]`
        # 清空 → stream_handler 渲染第二个「任务进度」step，显示全部 ⬜（用户反馈的 bug）。
        #
        # 用 messages[-1] 类型区分两种「tasks 为空」：
        #   · messages[-1] 是 HumanMessage → 用户新一轮输入（Web on_message 已解锁，
        #     此分支主要服务 CLI 模式）→ 允许降级重新规划
        #   · messages[-1] 是 AIMessage → 子 agent 刚执行完回流 → 禁止降级，
        #     让下方 if plan_locked 分支的安全阀把 next_agent 强制 END
        if (plan_locked and not existing_tasks
                and messages and isinstance(messages[-1], HumanMessage)):
            plan_locked = False
        next_agent = result.next_agent

        if plan_locked:
            # 已上锁：本回合不再让 LLM 重新规划 tasks，保留现状
            new_tasks = existing_tasks
            new_plan_locked = True
            # 安全阀：任务全做完但 LLM 仍想调子 agent → 强制 END
            if not new_tasks and next_agent != 'END':
                print(f"[安全阀] plan_locked=True 且 tasks 已空，但 LLM 想调用 {next_agent}，强制 END",
                      flush=True)
                next_agent = 'END'
                # 安全阀触发说明 LLM 没意识到任务已完成，此时 LLM 的 content 一定是错的
                # （通常是"正在调用 xxx..."这种路由话术），必须用 _fallback_supervisor_content
                # 从 messages 末尾找到子 agent 的真实总结来覆盖
                fallback = _fallback_supervisor_content(messages, 'END', existing_finished)
                if fallback:
                    content = fallback
                    print(f"[安全阀] content 已用子 agent 总结覆盖：{content[:80]}",
                          flush=True)
        else:
            # 未上锁：本回合允许 LLM 规划（首轮输入 / 上一轮做完后的新输入）
            proposed = list(result.tasks or [])
            if proposed:
                new_tasks = proposed
                new_plan_locked = True  # 接受规划 → 上锁
            else:
                # 寒暄 / 咨询类，LLM 没规划 tasks，保持未上锁
                new_tasks = existing_tasks
                new_plan_locked = False
        # finished_tasks 处理：
        # - 新一轮任务开始（进入时未上锁 plan_locked=False + 接受 LLM 新规划后 new_plan_locked=True）
        #   说明用户提了新需求，旧的 finished_tasks 是上一轮的历史，应清空，
        #   避免任务进度把上一轮的 [√] 和这一轮的 [ ] 混在一起显示
        # - 其他情况（已上锁中途回流 / 寒暄咨询）保留 state 中已有的（由 update_tasks_node 维护）
        if not plan_locked and new_plan_locked:
            new_finished = []
        else:
            new_finished = existing_finished

        # ── 标记「进行中」任务（动态 UI 三态：已完成[√] / 进行中[→] / 待执行[ ]） ──
        # 当 next_agent 指向某个子 agent 时，在 tasks 中把该 agent 对应的任务
        # 标记为 [→]（进行中），同时清除其他任务上残留的旧 [→] 标记。
        # update_tasks_node 在子 agent 执行完后再把 [→] → [√]。
        new_tasks = _mark_in_progress(new_tasks, next_agent)

        # ── 多任务最终回复：代码层拼装，绕过 LLM 压缩 ──
        # 当 next_agent=END 且已完成 ≥2 项任务时，LLM 倾向把各子 agent 的详细输出
        # 压缩成一行摘要（"已返回详情"），丢失所有细节。这里从 messages 中各子 agent
        # 标记的 AIMessage（未截断）直接拼装结构化回复，保留完整内容。
        # 单任务 / 寒暄场景不触发，保留 LLM 的自然回复。
        # 仅在「刚从子 agent 回到 supervisor」的回流轮拼装（此时 messages[-1] 是子 agent 的 AIMessage）；
        # 用户新提问轮 messages[-1] 是 HumanMessage，避免误用历史 finished_tasks 拼出固定文本，
        # 覆盖 LLM 本轮真实回复（这是「每轮回复都一样」的根因）
        if next_agent == 'END' and len(new_finished) >= 2 and isinstance(messages[-1], AIMessage):
            assembled = _assemble_final_reply(messages, new_finished)
            if assembled:
                print(f"[多任务汇总] 代码层拼装最终回复（{len(assembled)} 字符），替代 LLM 压缩版（{len(content)} 字符）",
                      flush=True)
                content = assembled

        # ── 任务完结：清空任务状态，让下一轮从干净 state 开始 ──
        # 触发：next_agent=END 且 tasks 空（所有任务做完 / 寒暄咨询 / 首轮）
        # 顺序保证：拼装（若有）在上一段已把 finished_tasks 内容写进 content，
        # 此时 state 可安全清空，不影响本回合回复
        if next_agent == 'END' and not new_tasks:
            new_finished = []

        # 耗时日志
        print(f"[耗时] supervisor LLM: {t1-t0:.2f}s | next_agent={next_agent} | tasks={len(new_tasks)} | plan_locked={new_plan_locked} | content_len={len(content)}",
              flush=True)
        return {
            'messages':[AIMessage(content=content)],
            'next_agent':next_agent,
            'tasks':new_tasks,
            'finished_tasks':new_finished,
            'last_executed_agent':'',  # supervisor 不消费 last_executed_agent，清空防止残留
            'plan_locked':new_plan_locked,
            }
    except Exception as e:
        t1 = time.time()
        print(f"[耗时] supervisor LLM 失败: {t1-t0:.2f}s | 错误: {e}", flush=True)
        return {
            'messages':[AIMessage(content=f'supervisor失败，原因:{e}')],
            }


def _fallback_supervisor_content(messages, next_agent, finished_tasks) -> str:
    """glm-4.7 偶尔输出空 content 时的兜底。
    策略：倒序找 messages 中最后一条「非空、无 tool_calls、非路由JSON」的 AIMessage
    （通常是子 agent 的 main_llm 输出的总结），复用它。
    """
    for msg in reversed(messages):
        if msg.__class__.__name__ != 'AIMessage':
            continue
        mc = (getattr(msg, 'content', '') or '').strip()
        if not mc:
            continue
        if getattr(msg, 'tool_calls', None):
            continue  # 跳过工具调用消息
        if mc.startswith('{') or mc.startswith('('):
            continue  # 跳过 supervisor 自己的路由 JSON / 旧兜底话术
        # 找到了子 agent 的总结性文字，复用它
        return f'📋 {mc[:300]}'
    # 实在找不到子 agent 总结，根据状态生成默认话术
    if finished_tasks:
        return f'✅ 已完成：{finished_tasks[-1]}'
    if next_agent and next_agent != 'END':
        return f'正在调用 {next_agent}...'
    return '✅ 所有任务已处理完毕'


def _assemble_final_reply(messages, finished_tasks) -> str:
    """多任务完成时，从 messages 中提取各子 agent 的详细输出，拼装结构化最终回复。

    为什么需要代码层拼装（而非依赖 LLM）：
      supervisor LLM 在 next_agent=END 时会自然倾向把多个子 agent 的输出压缩成
      一行摘要（如「已返回五险二金及附加福利详情」），丢失细节。即使 prompt 明确
      要求保留详细内容，LLM 也经常违反（模型本能 > prompt 约束）。更糟的是
      supervisor 看到的是 MAX_MSG_CHARS=2000 截断后的版本，长输出（KB 福利详情、
      HR 邮件分类列表）被截断后 LLM 根本看不到完整内容。

    本函数直接读取 messages 中各子 agent 标记（additional_kwargs.sub_agent）的
    AIMessage（未截断的完整输出），按 finished_tasks 顺序拼装，保留完整细节。

    Returns:
        拼装好的最终回复文本。若子 agent 输出不足 2 个（单任务/寒暄），返回空字符串，
        让调用方保留 LLM 的原始 content。
    """
    # 单任务或无任务 → 不拼装，交给 LLM
    if not finished_tasks or len(finished_tasks) < 2:
        return ''

    # 只收集「本轮」的子 agent 输出：最后一条 HumanMessage 之后带 sub_agent 标记的 AIMessage
    # 避免跨轮污染——历史轮次的子 agent 输出还在 messages 里，若一并收集，按顺序匹配时会
    # 被本轮同名 agent 的任务错误认领（最终回复里混入上轮联网搜索结果就是这个原因）
    last_human_idx = -1
    for i, msg in enumerate(messages):
        if isinstance(msg, HumanMessage):
            last_human_idx = i

    sub_results = []
    for i, msg in enumerate(messages):
        if i <= last_human_idx:  # 跳过历史轮次（本轮用户输入及之前的全部排除）
            continue
        if not isinstance(msg, AIMessage):
            continue
        ak = getattr(msg, 'additional_kwargs', {}) or {}
        agent = ak.get('sub_agent')
        if agent:
            content = msg.content if isinstance(msg.content, str) else str(msg.content)
            sub_results.append({'agent': agent, 'content': content})

    # 子 agent 输出不足 2 个 → 不值得拼装（可能是部分 agent 还没标记）
    if len(sub_results) < 2:
        return ''

    # 为每个 finished_task 匹配对应的子 agent 输出
    agent_names = ['HR_Email_Agent', 'Week_Report_Agent', 'Knowledge_Base_Agent', 'Meeting_Minutes_Agent', 'Tool_Agent']
    sections = []
    used_indices = set()

    for ft in finished_tasks:
        # 从 finished_task 文本中识别属于哪个 agent
        matched_agent = None
        for name in agent_names:
            if name in ft:
                matched_agent = name
                break

        # 找到该 agent 的输出（取第一个未使用的匹配）
        matched_content = None
        if matched_agent:
            for i, r in enumerate(sub_results):
                if i in used_indices:
                    continue
                if r['agent'] == matched_agent:
                    matched_content = r['content']
                    used_indices.add(i)
                    break

        # 清理 task 描述：去掉 [√] 标记和 agent 名前缀，得到干净的任务名
        clean_task = re.sub(r'\s*\[[√→ ]\]\s*', '', ft).strip()
        for name in agent_names:
            if clean_task.startswith(name):
                clean_task = clean_task[len(name):]
                break
        clean_task = re.sub(r'^[\s:：\-—、,，。\.]+', '', clean_task).strip() or ft

        if matched_content:
            sections.append(f"✅ {clean_task}\n{matched_content}")
        else:
            # 找不到对应子 agent 输出，保留任务名但标注无详情
            sections.append(f"✅ {clean_task}")

    header = "所有任务已全部完成，详细结果如下：\n\n"
    body = "\n\n".join(sections)
    return header + body


async def update_tasks_node(state:SupervisorState):
    """代码层任务流转：子 agent 执行完后，把对应 task 从 tasks 移到 finished_tasks。

    判定逻辑（最小侵入）：
      · 读 state['last_executed_agent']，没有就直接 return（supervisor 单独跑时也会进这里）
      · 在 tasks 里找第一个出现该 agent 名字的 task，迁移到 finished_tasks 并改 [ ] → [√]
      · 找不到匹配（任务描述没带 agent 名）时，把 tasks[0] 当作「当前任务」迁移

    LLM 不能直接修改 tasks/finished_tasks，所有流转必须经此节点，保证可追溯。
    """
    try:
        last_agent = (state.get('last_executed_agent') or '').strip()
        tasks = list(state.get('tasks', []))
        finished = list(state.get('finished_tasks', []))

        # 没有「刚执行完的 agent」标记 → 啥也不做（supervisor 单独路由的情况）
        if not last_agent or last_agent == 'END':
            return {'last_executed_agent': ''}

        # 找要标记为完成的任务索引
        target_idx = None
        for i, t in enumerate(tasks):
            if last_agent in t:
                target_idx = i
                break
        # 兜底：任务描述没带 agent 名时，默认第一个就是当前正在执行的
        if target_idx is None and tasks:
            target_idx = 0

        if target_idx is None:
            # tasks 已空但 last_executed_agent 还在，清掉标记即可
            return {'last_executed_agent': ''}

        done_task = tasks[target_idx]
        # 把 [→]（进行中）或 [ ]（待执行）改成 [√]（已完成），兼容各种写法
        if '[→]' in done_task:
            done_task = done_task.replace('[→]', '[√]')
        elif '[ ]' in done_task:
            done_task = done_task.replace('[ ]', '[√]')
        elif '[√]' not in done_task:
            done_task = (done_task.rstrip()) + ' [√]'

        new_tasks = [t for i, t in enumerate(tasks) if i != target_idx]
        new_finished = finished + [done_task]

        print(f"[update_tasks] 完成 1 项 → {done_task} | 剩余 tasks={len(new_tasks)}",
              flush=True)

        return {
            'tasks': new_tasks,
            'finished_tasks': new_finished,
            'last_executed_agent': '',  # 消费完即清空
        }
    except Exception as e:
        print(f"[update_tasks_node] 异常（任务状态未更新）: {e}", flush=True)
        # 安全兜底：清空 last_executed_agent，避免 supervisor 在回流时被卡住
        return {'last_executed_agent': ''}


async def Week_Report_node(state:SupervisorState):
    return {
        'messages':[AIMessage(content='周报智能体的任务已完成!')],
        'last_executed_agent':'Week_Report_Agent',
        }

async def compact_node(state:SupervisorState):
    try:
        print('[对话压缩中......]')
        messages = state['messages']
        #取出所有SystemMessage
        system_msgs = [msg for msg in messages if isinstance(msg, SystemMessage)]
        #取出最后一条的用户消息
        last_msg_content = messages[-1].content
        #重新构建HumanMessage
        last_msg = HumanMessage(content=last_msg_content)
        #需要压缩的消息
        to_compact = [msg for msg in messages if msg not in system_msgs]
        compact_result = await normal_llm.ainvoke([HumanMessage(content=f'请你精炼总结以下内容成一段摘要，保留关键信息:{to_compact}')])
        delete_actions = [RemoveMessage(id=msg.id) for msg in to_compact if msg.id]
        return {'messages':delete_actions + [SystemMessage(content=f'对话摘要:{compact_result.content}'),last_msg]}
    except Exception as e:
        return {'messages':[AIMessage(content=f'compact失败，原因:{e}')]}
    
#conditional_edge 条件边判断
def should_tools(state:SupervisorState):
    last_msg = state['messages'][-1]
    if hasattr(last_msg,'tool_calls') and last_msg.tool_calls:
        return 'tools'
    return END

# def should_compact(state:SupervisorState):
#     total_tokens = state['total_tokens']
#     if total_tokens > agent_config.compact_tokens:
#         return 'compact'
#     return 'supervisor'

def decide_agent(state:SupervisorState):
    next_agent = state['next_agent']
    if next_agent == 'HR_Email_Agent':
        return 'HR_Email_Agent'
    elif next_agent == 'Week_Report_Agent':
        return 'Week_Report_Agent'
    elif next_agent == 'Knowledge_Base_Agent':
        return 'Knowledge_Base_Agent'
    elif next_agent == 'Meeting_Minutes_Agent':
        return 'Meeting_Minutes_Agent'
    elif next_agent == 'Tool_Agent':
        return 'Tool_Agent'
    else:
        return END

#声明节点
supervisor_graph_build = StateGraph(SupervisorState)
supervisor_graph_build.add_node('compact',compact_node)
supervisor_graph_build.add_node('supervisor',supervisor_node)
supervisor_graph_build.add_node('HR_Email_Agent',hr_email_agent_node)
supervisor_graph_build.add_node('Week_Report_Agent',Week_Report_node)
supervisor_graph_build.add_node('Knowledge_Base_Agent',knowledge_base_agent_node)
supervisor_graph_build.add_node('Meeting_Minutes_Agent',meeting_minutes_agent_node)
supervisor_graph_build.add_node('Tool_Agent',tool_agent_node)
supervisor_graph_build.add_node('update_tasks',update_tasks_node)
# graph_build.add_node('tools',ToolNode(tools))

#声明边的关系
# graph_build.add_conditional_edges(START,should_compact)
supervisor_graph_build.add_edge(START,'supervisor')
supervisor_graph_build.add_conditional_edges('supervisor',decide_agent)
# graph_build.add_conditional_edges('supervisor',should_tools)
# graph_build.add_edge('tools','supervisor')
# 子 agent 执行完 → update_tasks（代码层维护 tasks/finished_tasks）→ 回到 supervisor
supervisor_graph_build.add_edge('HR_Email_Agent','update_tasks')
supervisor_graph_build.add_edge('Week_Report_Agent','update_tasks')
supervisor_graph_build.add_edge('Knowledge_Base_Agent','update_tasks')
supervisor_graph_build.add_edge('Meeting_Minutes_Agent','update_tasks')
supervisor_graph_build.add_edge('Tool_Agent','update_tasks')
supervisor_graph_build.add_edge('update_tasks','supervisor')


#graph必须complie
supervisor_graph = supervisor_graph_build.compile()

async def main():
    state = SupervisorState(
        messages = [SystemMessage(content=supervisor_prompt)],
        next_agent = '',
        tasks = [],
        finished_tasks = [],
        last_executed_agent = '',
        plan_locked = False
    )
    while True:
        user_input = input('[user]:').strip()
        if user_input == 'exit': break
        if not user_input: continue
        state['messages'].append(HumanMessage(content=user_input))
        print('[Supervisor-Agent]:',end='',flush=True)
        state = await supervisor_graph.ainvoke(state)
        print(state['messages'][-1].content)


# ─────────────────────────────────────────────
# 给 Web 入口（Chainlit）用的导出
# ─────────────────────────────────────────────
def create_initial_state() -> SupervisorState:
    """每个新会话调用一次，初始化 SupervisorState"""
    return SupervisorState(
        messages=[SystemMessage(content=supervisor_prompt)],
        next_agent='',
        tasks=[],
        finished_tasks=[],
        last_executed_agent='',
        plan_locked=False
    )


__all__ = ['supervisor_graph', 'create_initial_state', 'supervisor_prompt', 'main']


if __name__ == '__main__':
    # 直接 python Supervisor_Agent.py 才跑 CLI；
    # 被 web/app.py import 时不触发
    asyncio.run(main())