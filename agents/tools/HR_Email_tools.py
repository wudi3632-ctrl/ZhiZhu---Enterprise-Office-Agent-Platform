from pymilvus.model.dense import SentenceTransformerEmbeddingFunction
from sentence_transformers import CrossEncoder
from langchain_openai import ChatOpenAI
import numpy as np
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage, BaseMessage
from langchain_core.tools import tool
from tools.QQMailClient import QQMailClient
from my_config import agent_config
from define.define_state import Attachment, Email
from define.define_prompt import classify_llm_prompt, parse_llm_prompt
from define.define_state import HREmailState, Attachment, parse_schema, mail_classify_schema
import fitz,docx,asyncio
import os

# 从模型缓存获取预加载的模型
def _get_kb_models():
    """从模型缓存获取预加载的模型"""
    import sys
    backend_core_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../backend/core"))
    if backend_core_dir not in sys.path:
        sys.path.insert(0, backend_core_dir)

    from model_cache import get_embedding_function, get_reranker, get_db_client
    return (
        get_embedding_function(),
        get_reranker(),
        get_db_client()
    )


classify_llm = ChatOpenAI(
    model=agent_config.mid_model_name,
    api_key=agent_config.api_key,
    base_url=agent_config.base_url,
    temperature=agent_config.temperature,
    max_tokens=agent_config.max_tokens,
).with_structured_output(mail_classify_schema,method='json_schema')

parse_llm = ChatOpenAI(
    model=agent_config.high_model_name,
    api_key=agent_config.api_key,
    base_url=agent_config.base_url,
    temperature=agent_config.temperature,
    max_tokens=agent_config.max_tokens,
).with_structured_output(parse_schema,method='json_schema')

mail_client = QQMailClient(
    email_addr = agent_config.email_addr,
    auth_code = agent_config.auth_code
)

mail_client.connect()


# ⭐ 全局并发限制: 同时最多 3 个 LLM 请求(避免 GLM 429)
sem = asyncio.Semaphore(3)

async def _classify_one(mail: dict) -> Email:
    """处理单封邮件的分类"""
    mail_subject = mail['subject']
    mail_body = str(mail["body"]).replace('\r\n', '').replace('\r', '').replace('\n', '')
    mail_sender = mail['sender_email']
    mail_date = mail['date']

    att = mail["attachments"]
    if att:
        attachment = Attachment(file_name=att[0]['name'], file_path=att[0]['path'])
        att_name = att[0]['name']
    else:
        attachment = Attachment(file_name='', file_path='')
        att_name = '无'

    async with sem:
        response = await classify_llm.ainvoke([
            SystemMessage(content=classify_llm_prompt),
            HumanMessage(content=f"请根据以下邮件的内容进行分类:主题:{mail_subject},正文:{mail_body},附件名:{att_name}")
        ])
    print(f"[分类] {mail_subject[:20]}... → {response.class_id}")
    return Email(
        subject=mail_subject,
        body=mail_body,
        sender_mail=mail_sender,
        date=mail_date,
        attachment=attachment,
        class_id=int(response.class_id)
    )

def _resume_to_text(p: parse_schema) -> str:
    """和 init_milvus.resume_to_text 完全一致的拼装格式"""
    return (
        f"求职意向:{p.job_intention}\n"
        f"技能:{','.join(p.skills)}\n"
        f"学历:{p.degree}\n"
        f"工作年限:{p.years_of_experience}年\n"
        f"项目经历:{p.project_experience}"
    )

def _job_to_text(j: dict) -> str:
    """和 init_milvus.job_to_text 一致"""
    return (
        f"职位:{j['job_title']}\n"
        f"部门:{j['department']}\n"
        f"技能要求:{j['required_skills']}\n"
        f"学历要求:{j['required_degree']}\n"
        f"经验要求:{j['min_years']}年以上\n"
        f"岗位描述:{j['job_description']}"
    )

def _extract_resume_text(file_path: str) -> str:
    """同步:从 PDF/DOCX 提取文本
    注意:很多中文简历模板用文本框(txbxContent)排版,
    python-docx 的 .paragraphs 只读顶层 <w:p>,看不到文本框里的字。
    所以这里直接从 XML 抓所有 <w:t> 节点。
    """
    from docx.oxml.ns import qn
    text = ''
    if file_path.endswith('.pdf'):
        pdf_doc = fitz.open(file_path)
        for page in pdf_doc:
            text += page.get_text()
        pdf_doc.close()
    elif file_path.endswith('.docx'):
        word_doc = docx.Document(file_path)
        # ⭐ 关键:从整个 body 的 w:t 节点抽文本,包含 txbxContent 文本框
        t_nodes = word_doc.element.body.findall('.//' + qn('w:t'))
        text = ''.join(t.text or '' for t in t_nodes)
    return text.replace('\r\n', '').replace('\r', '').replace('\n', '')

async def _match_one_resume(email: Email) -> dict:
    """处理单封简历邮件的完整链路:解析→召回→精排"""
    file_path = email['attachment']['file_path']

    # 1. 提取文本(同步 IO,丢线程池)
    resume_content = await asyncio.to_thread(_extract_resume_text, file_path)
    # 2. parse_llm 结构化抽取(真 async,能并发,但用 sem 限流避免 429)
    async with sem:
        parse_result = await parse_llm.ainvoke([
            SystemMessage(content=parse_llm_prompt),
            HumanMessage(content=f'请按照要求解析下面的简历信息:{resume_content}')
        ])
    print(f"[parse] {email['sender_mail']} → {parse_result.job_intention}")

    # 获取预加载的模型
    embedding_function, reranker, db_client = _get_kb_models()

    # 3. 拼装 query + 向量化(同步 CPU,丢线程池)
    query_text = _resume_to_text(parse_result)
    query_vec = await asyncio.to_thread(
        embedding_function._encode_query,   # ⚠ 改成 _encode_query,加 BGE 前缀更准
        "为这个句子生成表示以用于检索相关文章:" + query_text
    )

    # 4. Milvus 向量召回(同步网络,丢线程池)
    search_results = await asyncio.to_thread(
        db_client.search,
        collection_name='job_positions',
        data=[np.float32(query_vec)],
        limit=10,
        output_fields=['job_title', 'department', 'required_skills',
                       'min_years', 'required_degree', 'job_description']
    )
    hits = search_results[0]   # ⚠ 嵌套列表,取 [0]

    # 5. Reranker 精排(同步 CPU,丢线程池)
    candidates = [hit['entity'] for hit in hits]
    pairs = [(query_text, _job_to_text(job)) for job in candidates]
    scores = await asyncio.to_thread(reranker.predict, pairs)   # np.array

    # 6. 按分数排序取 Top5
    ranked_idx = np.argsort(scores)[::-1][:5]
    matches = []
    for rank, idx in enumerate(ranked_idx, 1):
        job = candidates[idx]
        matches.append({
            'rank': rank,
            'job_title': job['job_title'],
            'department': job['department'],
            'score': round(float(scores[idx]), 4)
        })

    return {
        'sender': email['sender_mail'],
        'job_intention': parse_result.job_intention,
        'matches': matches
    }

@tool
async def read_and_classify_mail(limit: int) -> HREmailState:
    '''读取邮箱的邮件内容并做分类'''
    mails = mail_client.fetch_latest(limit)
    # ⭐ gather 并发 + Semaphore(3) 限流,既快又不会 429
    emails = await asyncio.gather(*[_classify_one(m) for m in mails])
    return {'messages': [AIMessage(content='读取并分类完成!')], 'emails': list(emails)}


@tool
async def parse_resume_and_RAG_search(hr_email_state: HREmailState) -> HREmailState:
    '''解析简历内容,并根据简历内容进行RAG搜索和匹配,给出面试者与岗位的匹配度得分'''
    emails = hr_email_state['emails']
    # 只处理 class_id=0 的简历邮件,gather 并发 + Semaphore(3) 限流
    resume_emails = [e for e in emails if e['class_id'] == 0]

    # ⭐ gather 并发 + Semaphore(3) 限流
    results = await asyncio.gather(*[_match_one_resume(e) for e in resume_emails])

    for r in results:
        top = r['matches'][0] if r['matches'] else None
        print(f"[RAG] {r['sender']} 求职:{r['job_intention']} → Top1: {top}")

    return {
        'messages': [AIMessage(content=f'简历匹配完成,共处理 {len(results)} 封')],
        'emails': emails,
        'match_results': results
    }



@tool 
async def send_mail(hr_email_state:HREmailState)->HREmailState:
    '''对所有简历邮件进行回复，不管筛选是否合适，都要发送邮件'''
    if 'match_results' in hr_email_state:
        print('含有match_results')
        match_results = hr_email_state['match_results']
        for match in match_results:
            if match['matches'][0]['score']<0.9:
                print('不合适')
                mail_client.send_mail(
                    to_email=match['sender'],
                    subject='初步筛选结果',
                    content='非常抱歉，您不满足该岗位的预期....'
                )
            else:
                print('合适')
                mail_client.send_mail(
                    to_email=match['sender'],
                    subject='初步筛选结果',
                    content='您已通过我们的简历筛选，我们邀请您进行线下面试....'
                )
    return {
        'messages':[AIMessage(content='已对所有简历邮件进行了回复!')],
        'emails':hr_email_state['emails'],
        'match_results':hr_email_state['match_results']
    }

tools = [read_and_classify_mail, send_mail, parse_resume_and_RAG_search]