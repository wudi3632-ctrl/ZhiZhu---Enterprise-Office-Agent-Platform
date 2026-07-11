from typing import Literal
from langchain_core.tools import tool
from my_config import agent_config
import os
from fastscheduler import FastScheduler
from scheduler.db import get_connection

scheduler = FastScheduler()


# ═══════════════════════════════════════════════════
# 基础工具（文件读写 + 联网搜索）
# ═══════════════════════════════════════════════════

@tool
def read_file(file_path: str) -> str:
    '''该函数用于读取指定路径的文件内容'''
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            return f'文件内容："{f.read()}"'
    except Exception as e:
        return f'读取内容失败，错误原因: {str(e)}'


@tool
def write_file(file_path: str, content: str) -> str:
    '''该函数用于向指定路径写入内容。如果文件或父级文件夹路径不存在，会自动创建它们'''
    try:
        dir_path = os.path.dirname(file_path)

        if dir_path and not os.path.exists(dir_path):
            os.makedirs(dir_path, exist_ok=True)

        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(content)

        return f'文件内容成功写入到 {file_path}！'

    except Exception as e:
        return f'写入文件失败，错误原因: {str(e)}'


@tool
def web_search(query: str, topic: Literal['general', 'finance', 'news'] = 'general', time_range: Literal['year', 'week', 'day'] = "year"):
    '''
    用于联网搜索相关信息的工具，当回答不上用户的问题时可以使用,
    query : 需要查询的问题
    topic : 查询的场景，可选的有(general: 通用,finance: 金融,news: 新闻)
    time_range : 时间范围，可选的有(year: 年, month: 月, week: 周, day:天)
    '''
    import concurrent.futures
    from tavily import TavilyClient

    timeout_s = agent_config.timeout_config.network_timeout

    def _do_search():
        # ⚠️ TavilyClient.__init__() 只接受 api_key / endpoint，
        #    不支持 timeout 参数。超时由外层线程池控制。
        client = TavilyClient(api_key=agent_config.tavily_api_key)
        return client.search(
            query=query,
            search_depth="advanced",
            topic=topic,
            time_range=time_range,
            max_results=15,
            include_answer="advanced",
            include_raw_content="markdown",
            country='china'
        )

    try:
        # 用线程池 + future.result(timeout) 实现真正的超时控制
        # （Windows 不支持 signal.alarm，concurrent.futures 是唯一跨平台方案）
        # shutdown(wait=False) 超时后不阻塞主线程，底层 HTTP 请求在后台自行完成
        executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix='tavily-search'
        )
        future = executor.submit(_do_search)
        try:
            response = future.result(timeout=timeout_s)
        finally:
            executor.shutdown(wait=False)

        answer = response.get('answer', '未获取到搜索结果摘要')
        return f'搜索结果：{answer}'
    except concurrent.futures.TimeoutError:
        print(f"[web_search] 搜索超时 ({timeout_s}s)", flush=True)
        return f'⚠️ 联网搜索超时（{timeout_s}s），请稍后重试'
    except Exception as e:
        print(f"[web_search] 搜索失败: {type(e).__name__}: {e}", flush=True)
        return f'⚠️ 联网搜索暂时不可用（{type(e).__name__}），请稍后重试'


# ═══════════════════════════════════════════════════
# 定时任务工具
# ═══════════════════════════════════════════════════
#
# 设计要点：
# 1. task_id 是 SQLite 自增主键（INTEGER），大模型不需要填，由数据库自动分配。
#    LLM 通过 get_scheduled_job 查到 task_id 后，再用它来 cancel/pause。
# 2. scheduler_job_id 是 FastScheduler 内部的 job 标识（如 "job_0"），
#    存在 SQLite 里做映射，cancel/pause 时用它操作 FastScheduler。
# 3. _execute_tasks 是 FastScheduler 到点后的回调，把 task_description 当作
#    "用户输入"跑完整的 supervisor_graph，和正常用户请求流程完全一样。
# 4. _execute_tasks 必须是 async 的（supervisor_graph.ainvoke 是协程），
#    FastScheduler 会自动用 asyncio.run() 包起来执行。

@tool
def add_scheduled_job(task_description: str, cron: str) -> str:
    '''创建定时任务。到点后系统会自动处理 task_description 描述的任务。

    Args:
        task_description: 任务描述，如"搜索今天的AI新闻并总结"
        cron: 5段cron表达式 "分 时 日 月 周"，如:
              "0 8 * * *" = 每天8点, "*/30 * * * *" = 每30分钟, "0 9 * * 1" = 每周一9点
    '''
    # 1. 先存 SQLite 拿到自增的 task_id（先插占位 job_id，后面再更新）
    conn = get_connection()
    try:
        conn.execute("""
            INSERT INTO scheduled_tasks (task_name, cron_expression, scheduler_job_id)
            VALUES (?, ?, ?)
        """, (task_description, cron, ''))
        conn.commit()
        task_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    finally:
        conn.close()

    # 2. 注册到 FastScheduler，传 task_id + task_description 进去
    #    到点时 FastScheduler 会调 _execute_tasks(task_id, task_description)
    scheduler.cron(cron).do(_execute_tasks, task_id, task_description)

    # 3. 拿 FastScheduler 分配的 job_id，写回 SQLite
    jobs = scheduler.get_jobs()
    scheduler_job_id = jobs[-1]['job_id'] if jobs else ''
    next_run = jobs[-1]['next_run'] if jobs else '未知'

    conn = get_connection()
    try:
        conn.execute(
            "UPDATE scheduled_tasks SET scheduler_job_id = ? WHERE task_id = ?",
            (scheduler_job_id, task_id)
        )
        conn.commit()
    finally:
        conn.close()

    return (f'✅ 定时任务已创建！\n'
            f'任务ID: {task_id}\n'
            f'描述: {task_description}\n'
            f'定时: {cron}\n'
            f'下次执行: {next_run}')


@tool
def get_scheduled_job() -> str:
    '''列出所有定时任务及其状态（从数据库查询，含已暂停的）'''
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM scheduled_tasks WHERE status != 'deleted' ORDER BY created_at DESC"
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return '当前没有任何定时任务'

    response = f'共 {len(rows)} 个定时任务:\n'
    for r in rows:
        last_run = r['last_run_at'] or '尚未执行'
        response += (
            f"  #{r['task_id']} [{r['status']}] "
            f"{r['task_name']} (cron: {r['cron_expression']}) "
            f"上次执行: {last_run}\n"
        )
        # 附带最近一次执行结果的摘要（截断到 200 字，完整结果用 get_task_result 查看）
        result = r['last_result']
        if result:
            preview = result[:200].replace('\n', ' ')
            if len(result) > 200:
                preview += '...(完整结果请用 get_task_result 查看)'
            response += f"     最近结果: {preview}\n"
        else:
            response += f"     最近结果: (暂无)\n"
    return response


@tool
def cancel_scheduled_job(task_id: int) -> str:
    '''取消（删除）指定ID的定时任务。取消后不可恢复。

    Args:
        task_id: 任务ID（数字），可通过 get_scheduled_job 查看
    '''
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT scheduler_job_id FROM scheduled_tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        if not row:
            return f'❌ 找不到任务 #{task_id}'

        # 1. 从 FastScheduler 删除
        if row['scheduler_job_id']:
            scheduler.cancel_job(job_id=row['scheduler_job_id'])

        # 2. SQLite 里软删除（status = deleted，数据保留可审计）
        conn.execute(
            "UPDATE scheduled_tasks SET status = 'deleted' WHERE task_id = ?", (task_id,)
        )
        conn.commit()
    finally:
        conn.close()

    return f'✅ 任务 #{task_id} 已取消'


@tool
def pause_scheduled_job(task_id: int) -> str:
    '''暂停指定ID的定时任务（暂停后可用 resume_scheduled_job 恢复）。

    Args:
        task_id: 任务ID（数字），可通过 get_scheduled_job 查看
    '''
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT scheduler_job_id FROM scheduled_tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        if not row:
            return f'❌ 找不到任务 #{task_id}'

        if row['scheduler_job_id']:
            scheduler.pause_job(job_id=row['scheduler_job_id'])

        conn.execute(
            "UPDATE scheduled_tasks SET status = 'paused' WHERE task_id = ?", (task_id,)
        )
        conn.commit()
    finally:
        conn.close()

    return f'⏸️ 任务 #{task_id} 已暂停'


@tool
def resume_scheduled_job(task_id: int) -> str:
    '''恢复已暂停的定时任务。

    Args:
        task_id: 任务ID（数字），可通过 get_scheduled_job 查看
    '''
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT scheduler_job_id, status FROM scheduled_tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        if not row:
            return f'❌ 找不到任务 #{task_id}'

        if row['status'] != 'paused':
            return f'⚠️ 任务 #{task_id} 当前状态为 {row["status"]}，无需恢复'

        if row['scheduler_job_id']:
            scheduler.resume_job(job_id=row['scheduler_job_id'])

        conn.execute(
            "UPDATE scheduled_tasks SET status = 'active' WHERE task_id = ?", (task_id,)
        )
        conn.commit()
    finally:
        conn.close()

    return f'▶️ 任务 #{task_id} 已恢复'


@tool
def get_task_result(task_id: int) -> str:
    '''查看指定定时任务的完整最近一次执行结果。

    定时任务到点后在后台自动执行，结果存入数据库但不会主动推送到页面。
    用这个工具查看某个任务的完整执行结果。

    Args:
        task_id: 任务ID（数字），可通过 get_scheduled_job 查看
    '''
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT task_name, last_result, last_run_at, status "
            "FROM scheduled_tasks WHERE task_id = ?",
            (task_id,)
        ).fetchone()
    finally:
        conn.close()

    if not row:
        return f'❌ 找不到任务 #{task_id}'

    if not row['last_result']:
        return f'任务 #{task_id}「{row["task_name"]}」尚未执行过，暂无结果。'

    return (
        f'📋 任务 #{task_id}「{row["task_name"]}」\n'
        f'状态: {row["status"]}\n'
        f'上次执行: {row["last_run_at"]}\n'
        f'执行结果:\n{row["last_result"]}'
    )


# ═══════════════════════════════════════════════════
# FastScheduler 到点回调
# ═══════════════════════════════════════════════════

async def _execute_tasks(task_id: int, task_description: str):
    """FastScheduler 到点后的回调函数。

    把 task_description 当作"用户输入"，跑完整的 supervisor_graph，
    和正常用户请求的处理流程完全一样。
    跑完后把结果存回 scheduled_tasks.last_result。

    ⚠️ 这里不能用任何 Chainlit API（user_session / cl.Message 等），
       因为定时任务跑在 FastScheduler 的 worker 线程里，没有 Chainlit 上下文。
    """
    # 延迟导入，打破循环依赖：
    # ToolAgent_tools → Supervisor_Agent → ToolAgent → ToolAgent_tools 会死循环
    from Supervisor_Agent import supervisor_graph
    from define.define_state import SupervisorState
    from define.define_prompt import supervisor_prompt
    from langchain_core.messages import HumanMessage, SystemMessage, AIMessage

    print(f"[_execute_tasks] 定时任务触发: #{task_id} - {task_description}", flush=True)

    state = SupervisorState(
        messages=[
            SystemMessage(content=supervisor_prompt),
            HumanMessage(content=task_description),
        ],
        next_agent='',
        tasks=[],
        finished_tasks=[],
        last_executed_agent='',
        plan_locked=False,
    )

    try:
        response = await supervisor_graph.ainvoke(state)

        # 从返回的 state 里倒序找最后一条 AIMessage 作为结果
        result_text = '(无回复内容)'
        if response and 'messages' in response:
            for msg in reversed(response['messages']):
                if isinstance(msg, AIMessage):
                    content = msg.content
                    result_text = content if isinstance(content, str) else str(content)
                    break

        print(f"[_execute_tasks] 任务 #{task_id} 执行完成，结果长度: {len(result_text)}", flush=True)

    except Exception as e:
        result_text = f'❌ 执行失败: {type(e).__name__}: {e}'
        print(f"[_execute_tasks] 任务 #{task_id} 执行异常: {e}", flush=True)

    # 存结果回 SQLite（截断到 5000 字防 token 过大）
    conn = get_connection()
    try:
        conn.execute("""
            UPDATE scheduled_tasks
            SET last_result = ?, last_run_at = CURRENT_TIMESTAMP
            WHERE task_id = ?
        """, (result_text[:5000], task_id))
        conn.commit()
    except Exception as db_err:
        print(f"[_execute_tasks] 存结果失败: {db_err}", flush=True)
    finally:
        conn.close()


# ═══════════════════════════════════════════════════
# 工具注册表
# ═══════════════════════════════════════════════════

tools = [
    read_file, write_file, web_search,
    add_scheduled_job, get_scheduled_job, get_task_result,
    cancel_scheduled_job, pause_scheduled_job, resume_scheduled_job,
]
