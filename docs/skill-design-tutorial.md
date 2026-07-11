# 从零设计自己的 Skill:让 Agent 像用 Claude Code 一样使用技能

> 本文教你在自己的 agent 项目里(**本仓库:FastAPI + LangGraph + LangChain 1.x + Vue**),从零复刻 Claude Code 式的 **skill 机制**。
> Demo skill 选的是**文档解析**(解析 txt / md / word / excel / pdf)。
>
> **覆盖**:原理心智模型 → 完整可落地设计 → **逐步实现(每步带可直接复制的代码)** → 接入现有 Tool_Agent。
>
> 代码风格严格匹配本仓库现有写法(`@tool` + `ChatOpenAI().bind_tools()` + `StateGraph` + `ToolNode`)。

---

## 目录

- [0. 核心认知:skill ≠ tool](#0-核心认知skill--tool)
- [1. 心智模型:skill 的四个机制](#1-心智模型skill-的四个机制)
- [2. 整体架构](#2-整体架构)
- [3. 逐步实现(每步带代码)](#3-逐步实现每步带代码)
  - [步骤 1:补依赖(openpyxl)](#步骤-1补依赖openpyxl)
  - [步骤 2:创建 skill 目录和 SKILL.md](#步骤-2创建-skill-目录和-skillmd)
  - [步骤 3:写 SkillLoader](#步骤-3写-skillloader)
  - [步骤 4:写文档解析底层工具](#步骤-4写文档解析底层工具)
  - [步骤 5:写 load_skill 工具](#步骤-5写-load_skill-工具)
  - [步骤 6:改造 Tool_Agent 接入 skill](#步骤-6改造-tool_agent-接入-skill)
  - [步骤 7:验证](#步骤-7验证)
- [4. 完整执行流](#4-完整执行流)
- [5. 设计准则与避坑](#5-设计准则与避坑)
- [6. 进阶:迁移更多 skill](#6-进阶迁移更多-skill)

---

## 0. 核心认知:skill ≠ tool

| | `@tool`(工具) | **skill(技能)** |
|---|---|---|
| 本质 | 一个**可执行函数** | 一段**指令 / 工作流**(Markdown) |
| 谁执行 | 你的代码(框架跑函数) | **LLM 自己**(读指令后一步步做) |
| 加载方式 | 全量塞进工具列表 | **用到才加载**(渐进式披露) |
| 能带什么 | 函数 + 参数 schema | 一整个目录(指令 + 脚本 + 模板 + 参考) |

**一句话**:
- `@tool` = "我给你一个函数,你喊一声,我跑完把结果还你。"
- skill = "我给你一本操作手册,你自己照着做,手册里要调哪些函数你自己决定。"

**文档解析为什么适合做成 skill?**
因为"解析文档"不是一个确定动作,而是一套**决策流程**(判断格式→选解析器→抽取→统一输出)。这套流程用自然语言写(SKILL.md)比写死在 Python 的 if-else 里灵活——以后加新格式(如 pptx),只改 SKILL.md,不改代码。

---

## 1. 心智模型:skill 的四个机制

### 机制 1:目录结构 —— 一个 skill 就是一个文件夹
```
skills/
  └── <skill-name>/
      ├── SKILL.md          # 核心:YAML 头 + Markdown 指令
      └── reference/xxx.md  # 可选:详细参考(LLM 按需再读)
```

### 机制 2:SKILL.md 的 frontmatter —— 决定"何时触发"
```yaml
---
name: parse-document
description: 解析各种格式的文档...  # ← LLM 只看这一行决定用不用这个 skill
allowed-tools: read_file extract_pdf_text ...
disable-model-invocation: false   # true = 只能用户手动调
---
```
**`description` 是命门**:场景明确、互相不重叠。

### 机制 3:渐进式披露(progressive disclosure)—— 最关键设计
> 启动时只加载每个 skill 的 `description`;完整指令正文**用到时才加载**。

这是 skill 能"做很多事又不臃肿"的根本。30 个 skill 平时只占 30 行 description 的 token,用到哪个才加载哪个的全文。

### 机制 4:两种触发方式
- **用户显式**:"用 parse-document 解析这个文件" —— 100% 触发。
- **LLM 自动匹配**:LLM 看 description 清单,觉得匹配就自己加载并执行。

---

## 2. 整体架构

```
┌─────────────────────────────────────────────────────────────┐
│  启动期(一次性)                                            │
│  skills/ 目录 ──扫描(只读YAML)──► SkillLoader            │
│                                     缓存 {name, desc, 路径} │
│                                              │ 描述清单        │
│                                              ▼                │
│  System Prompt(拼进 tool_llm_prompt)                       │
│   "你有以下技能,用到时调 load_skill(name) 读全文:           │
│    - parse-document: 解析各种格式文档..."                    │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│  运行期(LLM 驱动)                                           │
│  用户:"解析这个 pdf"                                         │
│    → LLM 匹配 parse-document                                 │
│    → 调 load_skill("parse-document")  ◄── 这是一个 @tool     │
│    → 正文作为 ToolMessage 回灌                                │
│    → LLM 读指令,自主调底层工具(extract_pdf_text 等)          │
│    → 按 SKILL.md 的输出结构组织结果                           │
└─────────────────────────────────────────────────────────────┘
```

**两层结构(务必分清):**
- **底层 = `@tool` 工具**:`read_file` / `extract_pdf_text` / `extract_excel_sheets` ... 确定性函数,手脚。
- **上层 = skill**:SKILL.md 写的工作流,告诉 LLM 怎么编排底层工具。大脑的流程手册。

> **skill 编排 tool,LLM 执行编排。** 这是整个机制的浓缩。

---

## 3. 逐步实现(每步带代码)

下面 7 步,严格按顺序做。每步都是独立可验证的。

### 步骤 1:补依赖(openpyxl)

你的 `requirements.txt` 已有 `PyMuPDF`(pdf)、`python-docx`(word),但**没有 excel 的解析库**。

**做什么**:给 `agent-system/requirements.txt` 加一行,然后安装。

```diff
  PyMuPDF==1.28.0
  python-docx==1.2.0
+ openpyxl==3.1.5            # excel(.xlsx)解析,read_only 模式省内存
  beautifulsoup4==4.15.0
```

**安装命令**(在 agent 环境里):
```bash
conda activate agent
pip install openpyxl==3.1.5
```

> .xls(老格式)openpyxl 不支持,但企业场景 99% 是 .xlsx,够用。真要兼容老 .xls 再加 `xlrd`。

---

### 步骤 2:创建 skill 目录和 SKILL.md

**做什么**:在 `agent-system/` 下建 `skills/parse-document/` 目录,写两个文件。

#### 文件 1:`agent-system/skills/parse-document/SKILL.md`

```markdown
---
name: parse-document
description: 解析各种格式的文档(txt/md/word/excel/pdf),抽取文本或结构化内容。
  当用户上传文档、要求"读取/解析/提取文档内容"、或需要把文档内容喂给后续步骤时使用。
  支持格式:.txt .md .docx .xlsx .pdf。
allowed-tools: read_file extract_docx_text extract_excel_sheets extract_pdf_text
---

# 文档解析技能

你的任务是解析用户提供的文档,抽取内容,以**统一、干净**的形式输出。

## 执行流程

1. **判断格式**:从文件扩展名确定文档类型。
2. **选解析方式**(见下表)。
3. **抽取内容**:调用对应的底层工具。
4. **清洗输出**:去掉页眉页脚、多余空行;保留有意义的结构(标题层级、表格)。
5. **统一返回**:用下面的"标准输出结构"返回结果。

## 格式 → 解析方式 速查

| 格式 | 解析工具 | 注意事项 |
|---|---|---|
| .txt / .md | `read_file` | 直接读文本;md 保留原始标记;GBK 自动降级 |
| .docx | `extract_docx_text` | 保留段落和标题层级 |
| .xlsx | `extract_excel_sheets` | **按 sheet 抽取**,保留表格,数字别丢精度 |
| .pdf | `extract_pdf_text` | 文字版直接抽;返回为空疑似扫描版,告知用户需 OCR |

## 标准输出结构

解析完成后,按这个结构组织返回:
- **格式**:文档实际格式
- **概要**:一句话说清这是什么文档(1 行)
- **正文 / 结构化内容**:
  - 纯文本(txt/md/docx):按段落返回
  - 表格(xlsx):按 sheet,每张表用 markdown 表格呈现
  - pdf:按页或按段落返回

## 常见坑

- excel 合并单元格:抽取后标注被合并的范围。
- pdf 双栏排版:抽取顺序可能错乱,输出时提示用户。
- txt 编码:UTF-8 失败要自动降级到 GBK。
```

#### 文件 2:`agent-system/skills/parse-document/reference/format-strategy.md`

```markdown
# 各格式详细解析策略

(这个文件平时不加载,只当 SKILL.md 提示"读取详细策略"时才读 —— 二级渐进式披露)

## Excel 复杂表格
- 合并单元格:openpyxl 的 merged_cells.ranges 给出合并范围,抽取时记录"此单元格由 X 合并"
- 多级表头:识别前 2 行是否为表头,合并多行表头为一个字段名

## PDF 结构化
- 双栏:按页面宽度切左右两栏,分别抽再拼接
- 表格:用 PyMuPDF 的 page.find_tables() 提取表格区域

## Word 样式
- Heading 1/2/3 → markdown 的 # / ## / ###
- 表格 → markdown 表格
```

> **为什么策略单独放 reference?** 因为它长。写进 SKILL.md 会撑大每次加载。放 reference,LLM 只在需要细节时才读——二级渐进式披露。

---

### 步骤 3:写 SkillLoader

**做什么**:新建 `agent-system/skills/skill_loader.py`,实现"扫描目录 + 只读 frontmatter + 按需读正文"。

**完整代码**:

```python
"""skill 加载器(agent-system/skills/skill_loader.py)

复刻 Claude Code 的渐进式披露:
  · 启动时 scan():扫描所有 SKILL.md,只解析 YAML frontmatter,缓存 {name, desc, 路径}
  · 运行时 load_body(name):读取某个 skill 的正文(去掉 frontmatter)
  · 运行时 read_reference(name, ref):读取 skill 目录下的参考文档(二级披露)

设计原则:
  · 正文缓存(一次会话可能多次加载同一个 skill,不重复读文件)
  · 解析失败不影响其它 skill(一个坏 SKILL.md 不让整个系统崩)
"""
import os
import threading
import yaml  # pyyaml,已在 langchain 依赖链里

# 本文件在 agent-system/skills/,SKILLS_DIR 就是 skills/ 根
SKILLS_DIR = os.path.dirname(os.path.abspath(__file__))


class SkillLoader:
    def __init__(self, skills_dir: str = SKILLS_DIR):
        self.skills_dir = skills_dir
        self._lock = threading.Lock()
        # 元数据:{ skill_name: {"desc": str, "dir": str} }
        self._registry: dict[str, dict] = {}
        # 正文缓存:{ skill_name: body_str }
        self._body_cache: dict[str, str] = {}

    def scan(self) -> None:
        """启动时调用:遍历 */SKILL.md,只解析 frontmatter。"""
        self._registry.clear()
        if not os.path.isdir(self.skills_dir):
            print(f"[skill_loader] skills 目录不存在: {self.skills_dir}", flush=True)
            return

        for name in os.listdir(self.skills_dir):
            skill_dir = os.path.join(self.skills_dir, name)
            skill_file = os.path.join(skill_dir, "SKILL.md")
            if not os.path.isfile(skill_file):
                continue
            try:
                meta = self._parse_frontmatter(skill_file)
                if meta and meta.get("name") and meta.get("description"):
                    self._registry[meta["name"]] = {
                        "desc": meta["description"],
                        "dir": skill_dir,
                    }
                else:
                    print(f"[skill_loader] 跳过 {name}:缺少 name 或 description", flush=True)
            except Exception as e:
                # 一个坏 skill 不影响其它
                print(f"[skill_loader] 解析 {name} 失败: {type(e).__name__}: {e}", flush=True)

        print(f"[skill_loader] 已加载 {len(self._registry)} 个 skill: "
              f"{list(self._registry.keys())}", flush=True)

    def _parse_frontmatter(self, skill_file: str) -> dict | None:
        """解析 SKILL.md 的 YAML 头(--- 之间的部分)。"""
        with open(skill_file, "r", encoding="utf-8") as f:
            text = f.read()
        if not text.startswith("---"):
            return None
        # 第一个 --- 到第二个 --- 之间是 frontmatter
        end = text.find("---", 3)
        if end < 0:
            return None
        front = text[3:end]
        return yaml.safe_load(front) or {}

    def descriptions_block(self) -> str:
        """生成拼进 system prompt 的技能清单(只含描述,不含正文)。"""
        if not self._registry:
            return ""
        lines = ["", "# 可用技能(用到时调用 load_skill 读取完整指令)", ""]
        for name, meta in self._registry.items():
            # description 可能多行,压成一行进清单
            desc = " ".join(meta["desc"].split())
            lines.append(f"- {name}: {desc}")
        lines.append("")
        lines.append("判断原则:任务匹配某技能描述时,先调用 load_skill(\"<技能名>\") 加载其指令,再按指令执行。")
        lines.append("若无匹配技能,直接回答或使用基础工具。")
        return "\n".join(lines)

    def load_body(self, name: str) -> str:
        """运行时调用:读取某 skill 的正文(去掉 frontmatter)。带缓存。"""
        # 双重检查锁缓存
        if name in self._body_cache:
            return self._body_cache[name]
        with self._lock:
            if name in self._body_cache:
                return self._body_cache[name]
            meta = self._registry.get(name)
            if not meta:
                return f"[错误] 找不到技能: {name}"
            skill_file = os.path.join(meta["dir"], "SKILL.md")
            with open(skill_file, "r", encoding="utf-8") as f:
                text = f.read()
            # 去掉 frontmatter
            if text.startswith("---"):
                end = text.find("---", 3)
                if end >= 0:
                    text = text[end + 3:].lstrip("\n")
            self._body_cache[name] = text
            return text

    def read_reference(self, name: str, ref_name: str) -> str:
        """二级披露:读取 skill 目录下 reference/ 里的参考文档。"""
        meta = self._registry.get(name)
        if not meta:
            return f"[错误] 找不到技能: {name}"
        ref_path = os.path.join(meta["dir"], "reference", ref_name)
        if not ref_path.endswith(".md"):
            ref_path += ".md"
        if not os.path.isfile(ref_path):
            return f"[错误] 参考文档不存在: {ref_name}"
        with open(ref_path, "r", encoding="utf-8") as f:
            return f.read()


# 模块级单例:整个进程共享一个 loader
skill_loader = SkillLoader()
skill_loader.scan()
```

> **注意最后一行**:`skill_loader.scan()` 在模块导入时就执行。所以 Tool_Agent 导入这个模块时,skill 清单就已经加载好了。这是惰性加载——首次 import 才扫描,且只扫一次。

---

### 步骤 4:写文档解析底层工具

**做什么**:在 `agent-system/agents/tools/` 下新建 `doc_parse_tools.py`,定义 4 个 `@tool`(pdf/word/excel 的解析器)。复用你 requirements.txt 里已有的 PyMuPDF / python-docx / openpyxl。

**完整代码**:

```python
"""文档解析底层工具(agent-system/agents/tools/doc_parse_tools.py)

这些是 skill 的"手脚"——确定性的解析函数。
parse-document 这个 skill(SKILL.md)会指导 LLM 何时调用它们。
"""
import os
from langchain_core.tools import tool


@tool
def extract_pdf_text(file_path: str) -> str:
    '''解析 PDF 文档,抽取全部文本。按页返回。
    仅支持文字版 PDF;若返回为空,说明是扫描版(图片),需 OCR。

    Args:
        file_path: PDF 文件的绝对路径
    '''
    import fitz  # PyMuPDF
    try:
        doc = fitz.open(file_path)
        pages = []
        for i, page in enumerate(doc):
            text = page.get_text().strip()
            if text:
                pages.append(f"--- 第 {i + 1} 页 ---\n{text}")
        doc.close()
        if not pages:
            return "⚠️ PDF 无可抽取文字(疑似扫描版/图片 PDF,需 OCR)"
        return "\n\n".join(pages)
    except Exception as e:
        return f"❌ PDF 解析失败: {type(e).__name__}: {e}"


@tool
def extract_docx_text(file_path: str) -> str:
    '''解析 Word(.docx)文档,保留段落和标题层级。Heading 转为 markdown 标题。

    Args:
        file_path: .docx 文件的绝对路径
    '''
    from docx import Document
    try:
        doc = Document(file_path)
        lines = []
        for para in doc.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            style = (para.style.name or "").lower()
            # Heading 1~3 → # ## ###
            if "heading 1" in style:
                lines.append(f"# {text}")
            elif "heading 2" in style:
                lines.append(f"## {text}")
            elif "heading 3" in style:
                lines.append(f"### {text}")
            else:
                lines.append(text)
        return "\n\n".join(lines) if lines else "⚠️ Word 文档为空"
    except Exception as e:
        return f"❌ Word 解析失败: {type(e).__name__}: {e}"


@tool
def extract_excel_sheets(file_path: str) -> str:
    '''解析 Excel(.xlsx)文档。按 sheet 抽取,每张表转成 markdown 表格。
    保留表格结构,数字保持原始精度。

    Args:
        file_path: .xlsx 文件的绝对路径
    '''
    from openpyxl import load_workbook
    try:
        wb = load_workbook(file_path, read_only=True, data_only=True)
        sheets_text = []
        for ws in wb.worksheets:
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                continue
            # markdown 表格:表头 + 分隔行 + 数据行
            header = rows[0]
            body = rows[1:]
            md = ["| " + " | ".join("" if c is None else str(c) for c in header) + " |",
                  "|" + "---|" * len(header)]
            for row in body:
                md.append("| " + " | ".join("" if c is None else str(c) for c in row) + " |")
            sheets_text.append(f"### Sheet: {ws.title}\n\n" + "\n".join(md))
        wb.close()
        return "\n\n".join(sheets_text) if sheets_text else "⚠️ Excel 无数据"
    except Exception as e:
        return f"❌ Excel 解析失败: {type(e).__name__}: {e}"
```

> **为什么这些是 `@tool` 而不是写进 SKILL.md?** 因为它们是确定性函数,需要真正执行代码(调库解析文件)。skill 的指令正文是给 LLM 看的"什么时候调它们"。**底层=tool,流程=skill。**

---

### 步骤 5:写 load_skill 工具

**做什么**:新建 `agent-system/agents/tools/skill_tools.py`。这是复刻 skill 机制的**核心枢纽**——一个 `@tool`,作用是"把某 skill 的指令正文喂给 LLM"。

**完整代码**:

```python
"""skill 调度工具(agent-system/agents/tools/skill_tools.py)

load_skill 是复刻 Claude Code skill 机制的核心:
  它本身是一个 @tool,但它的"返回值"不是业务结果,
  而是某个 skill 的完整指令正文 —— LLM 读到后照着执行。

这就是"渐进式披露"的运行时实现:
  平时只有描述在 system prompt 里;LLM 调 load_skill 才把正文加载进上下文。
"""
from langchain_core.tools import tool
from skills.skill_loader import skill_loader


@tool
def load_skill(name: str) -> str:
    '''加载某个技能的完整指令。当你判断当前任务匹配某个技能时调用。
    会返回该技能的执行流程,你照着执行即可,执行中可调用其中提到的底层工具。

    Args:
        name: 技能名,如 "parse-document"
    '''
    return skill_loader.load_body(name)


@tool
def read_skill_reference(skill_name: str, ref_name: str) -> str:
    '''读取某个技能目录下的参考文档(当技能正文提示"读取详细策略"时使用)。

    Args:
        skill_name: 技能名,如 "parse-document"
        ref_name: 参考文档名(不带 .md 后缀),如 "format-strategy"
    '''
    return skill_loader.read_reference(skill_name, ref_name)
```

> **这个文件是整个机制的钥匙。** `load_skill` 看起来像个普通工具,但它的语义是"加载知识进上下文",而不是"执行一个动作"。LLM 调用它 → 拿到 SKILL.md 正文 → 作为 ToolMessage 进入对话 → LLM 接着按指令调底层工具。这和 Claude Code 的机制完全一致。

---

### 步骤 6:改造 Tool_Agent 接入 skill

这是唯一要改**现有代码**的步骤。改三处:

#### 改动 1:把新工具加进注册表

**文件**:`agent-system/agents/tools/ToolAgent_tools.py` 的末尾(第 384 行附近的 `tools = [...]`)。

**做什么**:导入新工具,加进 `tools` 列表。

```python
# 在文件顶部 import 区加:
from tools.doc_parse_tools import extract_pdf_text, extract_docx_text, extract_excel_sheets
from tools.skill_tools import load_skill, read_skill_reference

# 改 tools 注册表(第 384 行):
tools = [
    read_file, write_file, web_search,
    add_scheduled_job, get_scheduled_job, get_task_result,
    cancel_scheduled_job, pause_scheduled_job, resume_scheduled_job,
    # ── 文档解析(skill 的底层工具)──
    extract_pdf_text, extract_docx_text, extract_excel_sheets,
    # ── skill 调度(加载技能指令)──
    load_skill, read_skill_reference,
]
```

#### 改动 2:把 skill 清单拼进 Tool_Agent 的 system prompt

**文件**:`agent-system/agents/define/define_prompt.py` 末尾的 `tool_llm_prompt`(第 269 行)。

**做什么**:导入 skill_loader,把技能清单拼进 prompt。

```python
# define_prompt.py 顶部加导入:
from skills.skill_loader import skill_loader

# 把 tool_llm_prompt 改成函数,动态拼 skill 清单:
def build_tool_llm_prompt() -> str:
    base = """你是一个工具库智能体,擅长使用各种工具。
基于用户的问题进行工具的调用,解决用户问题。
若拿不准或不知道怎么回答用户问题,则上网进行搜索,根据答案再分析给出回答。
每次调用工具返回时需要总结一下完成了什么内容,
下一步该调用什么工具或什么都不做。"""
    # 把 skill 清单拼进 prompt(渐进式披露:只含描述)
    return base + skill_loader.descriptions_block()

# 保留一个模块级常量供其它地方兼容(如果有的话):
tool_llm_prompt = build_tool_llm_prompt()
```

> 注意:`agent-system/` 必须在 `sys.path` 里,`from skills.skill_loader import ...` 才能解析。你的项目里 `agents/` 已经在 sys.path(其它文件都 `from tools.xxx import`),但 `skills/` 在 `agent-system/` 下,和 `agents/` 平级。需要确认启动时 `agent-system/` 根在 sys.path。**见下面的"路径问题排查"。**

#### 改动 3:Tool_Agent 里用新 prompt

**文件**:`agent-system/agents/ToolAgent.py` 第 79 行。

**做什么**:如果 tool_llm_prompt 改成了函数调用(上面 `tool_llm_prompt = build_tool_llm_prompt()` 已是字符串常量,**这里其实不用改**)。保持原样:
```python
SystemMessage(content=tool_llm_prompt),
```
因为 `tool_llm_prompt` 现在是 `build_tool_llm_prompt()` 的返回值(字符串),类型没变。

> 如果你想让 skill 清单在每次请求时刷新(比如运行时新增了 skill 文件),才需要改成 `build_tool_llm_prompt()` 调用。否则常量即可。

#### 路径问题排查(重要)

`from skills.skill_loader import skill_loader` 要求 `agent-system/` 在 sys.path。检查你后端怎么启动的:

- **如果从 `agent-system/` 根启动**(`python web/backend/main.py` 且 main.py 把根加入了 sys.path):`skills/` 可解析。
- **如果 cwd 是 `web/backend/`**:可能解析不到。

**最稳的做法**:在 `skill_loader.py` 里把 `agent-system/` 根加进 sys.path(仿照你 `model_cache.py` 的写法)。在 `skill_loader.py` 顶部加:

```python
import os, sys
# 本文件在 agent-system/skills/,上两级是 agent-system/ 根
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
```

---

### 步骤 7:验证

**做什么**:重启后端,发个文档解析请求,看 skill 机制跑起来。

1. **重启后端**:在跑 `python main.py` 的终端 Ctrl+C,重新 `python main.py`。
   - 启动日志应看到:`[skill_loader] 已加载 1 个 skill: ['parse-document']`
   - 如果没看到,说明 `skill_loader` 没被导入(检查 ToolAgent_tools.py 的 import 是否执行)。

2. **测试请求**(在前端发,或 curl):
   ```
   帮我解析这个文件:/path/to/某文档.pdf
   ```
   (或先通过前端上传功能传一个文档,再让它解析)

3. **预期行为**:
   - Tool_Agent 收到任务 → LLM 看 prompt 里的 skill 清单 → 匹配 `parse-document`
   - LLM 调用 `load_skill("parse-document")` → 拿到指令正文
   - LLM 按指令判断是 pdf → 调用 `extract_pdf_text`
   - LLM 按"标准输出结构"组织结果返回

4. **怎么确认 skill 真的触发了**:在后端日志里会看到工具调用记录(Tool_Agent 调了 `load_skill` 再调 `extract_pdf_text`)。如果 LLM 直接调 `extract_pdf_text` 没先调 `load_skill`,说明 prompt 里的 skill 清单没拼进去——回步骤 6 检查 `descriptions_block()` 是否返回了内容。

---

## 4. 完整执行流

以用户"帮我解析季度报告.pdf"为例:

```
1. supervisor 路由 → Tool_Agent
   (Tool_Agent 的 system prompt 里已带 parse-document 的描述)

2. Tool_Agent 的 main_llm_node 调 LLM
   LLM 推理:"文档解析任务" → 匹配 parse-document
   LLM 输出 tool_call: load_skill("parse-document")

3. should_tools 检测到 tool_calls → 进 tools 节点(ToolNode)
   ToolNode 执行 load_skill → skill_loader.load_body 读 SKILL.md 正文
   → 正文作为 ToolMessage 回灌 messages

4. 回到 main_llm_node,LLM 读到完整指令
   → 判断格式是 pdf
   LLM 输出 tool_call: extract_pdf_text(path="...季度报告.pdf")

5. tools 节点执行 extract_pdf_text(PyMuPDF 抽文字)→ 返回文本

6. 回到 main_llm_node,LLM 按 SKILL.md 的"标准输出结构"组织内容
   → 若遇复杂表格,调 read_skill_reference("parse-document","format-strategy") 读策略
   → 没有 tool_calls 了 → should_tools 返回 END

7. Tool_Agent 返回结构化解析结果 → supervisor 转给用户
```

注意第 4 步:**LLM 读 skill 后自主决定调哪些底层 tool、什么顺序。** 同一套机制,解析 pdf 调 `extract_pdf_text`,解析 excel 调 `extract_excel_sheets`——**流程由 LLM 根据 SKILL.md 动态决定,不是写死的 if-else。**

---

## 5. 设计准则与避坑

1. **description 是命门。** 场景明确、互相不重叠。宁可多写一句"用于 XX 场景"。
2. **正文别太长(< 500 字)。** 复杂内容拆到 `reference/`,让 LLM 按需读(二级披露)。
3. **底层 = tool,流程 = skill,别混。** "解析 pdf"是 tool,"怎么编排解析流程"是 skill。
4. **缓存正文。** SkillLoader 用了双重检查锁缓存,别每次读文件。
5. **一个 skill 只做一类事。** 别把"解析文档"和"总结文档"塞一个 skill。
6. **高危动作设 `disable-model-invocation: true`。** 目前 loader 没强制读这个字段,你可以扩展:`scan()` 时如果该字段为 true,就不把描述放进清单(只能用户显式触发)。
7. **先 1 个 skill 跑通,再加第 N 个。** 别一开始建 10 个,description 互相打架,调试地狱。

---

## 6. 进阶:迁移更多 skill

跑通 parse-document 后,把现有业务流程逐步迁成 skill:

| 现有 | 迁成 skill | 底层 tool(保留) |
|---|---|---|
| `Week_Report_Agent` 的周报流程 | `skills/generate-weekly-report/SKILL.md` | 查 git、调 OA、套模板 |
| `HR_Email_Agent` 的简历流程 | `skills/screen-resume/SKILL.md` | 解析简历、匹配岗位 |
| `Knowledge_Base_Agent` 的检索流程 | `skills/kb-qa/SKILL.md` | 向量检索、rerank |

**迁移原则**:把"流程编排"(现在写死在各 agent 的 Python 里)抽成 SKILL.md(自然语言),底层能力保留为 `@tool`。这样流程可调、可版本化(改 SKILL.md 即可,不动 Python)。

> 记住核心心智模型:**skill 是给 LLM 的操作手册,不是给代码调用的函数。LLM 读手册、自己执行、自主编排底层 tool —— 这就是 skill 区别于 tool 的全部。**

---

## 7. 元 skill:让 agent 学会自己创建 skill

这是 skill 机制的**高阶玩法,也是最有意思的部分** —— 用一个 skill 来教 agent 怎么造 skill。Claude Code 自己就是这么干的(它内置了"帮你创建 skill"的能力)。

这叫**自举(bootstrapping)** / 元能力(meta-ability):系统能自我生长——你跟它说"我需要一个能 XX 的 skill",它就自己写一个出来,而且**写完当场就能用**。

### 7.1 设计思路:为什么是"一个 skill + 两个工具"

`create-skill` 要做的事是"写文件 + 立即生效"。拆开看:

- **写 SKILL.md 文件** → 这是确定性动作 → 做成 `@tool`(`write_skill`)
- **立即让新 skill 生效**(重新扫描)→ 确定性动作 → 做成 `@tool`(`reload_skills`)
- **"什么时候该造 skill、造的 skill 怎么写才合格"** → 这是流程/知识 → 写成 **skill**(SKILL.md)

所以结构是:
```
skills/create-skill/
  └── SKILL.md              # 教 LLM:何时造 skill、SKILL.md 该怎么写
```
配套两个底层工具:
```
agents/tools/skill_tools.py  (扩展现有文件)
  ├── write_skill(name, description, content)   # 把 LLM 写好的内容落盘成 SKILL.md
  └── reload_skills()                            # 立即重新扫描,让新 skill 当次可用
```

> **关键洞察**:`create-skill` 这个元 skill 本身,和它造出来的普通 skill,是**完全对等的** —— 都是一个目录 + SKILL.md,都被同一个 SkillLoader 加载。系统没有"特殊 skill",这种对等性正是自举能成立的基础。

### 7.2 循环依赖的妙处(也是坑)

`create-skill` 被加载后,它的描述会进 system prompt 的 skill 清单。LLM 看到"有 create-skill 这个能力",才会去用它。但 `create-skill` 自己也是靠 SkillLoader 扫描进来的 —— **它不特殊,就是 skills/ 下的一个普通文件夹**。

这意味着:**只要把 `skills/create-skill/SKILL.md` 文件放进去,重启一次后端,这个元能力就永久存在了。** 以后 agent 随时能造新 skill,不需要你再碰代码。

### 7.3 逐步实现

#### 步骤 A:给 SkillLoader 加 reload 方法

**文件**:`agent-system/skills/skill_loader.py`

**做什么**:reload 时要清缓存重新扫描(新 skill 才能被发现),但不清正文缓存里有用的部分。

在 `SkillLoader` 类里加一个方法:

```python
    def reload(self) -> str:
        """重新扫描 skills 目录,让运行时新增的 skill 立即被发现。
        清空注册表和缓存后重新 scan。
        返回加载结果摘要,供工具回显。"""
        self._registry.clear()
        self._body_cache.clear()
        self.scan()
        return f"已重新加载,当前共 {len(self._registry)} 个 skill: {list(self._registry.keys())}"
```

> 为啥清 `_body_cache`?因为可能有 skill 被改了内容,reload 后要重新读。

#### 步骤 B:写 write_skill 和 reload_skills 两个工具

**文件**:`agent-system/agents/tools/skill_tools.py`(扩展你步骤 5 已经建的这个文件)

**做什么**:在现有 `load_skill` / `read_skill_reference` 下面,再加两个 `@tool`。

```python
import os
import re
from langchain_core.tools import tool
from skills.skill_loader import skill_loader, SKILLS_DIR


@tool
def write_skill(name: str, description: str, content: str) -> str:
    '''创建一个新的 skill(技能)。会把内容写成 skills/<name>/SKILL.md 文件。
    写完后该 skill 不会自动生效,你需要接着调用 reload_skills() 让它立即可用。

    name 必须是合法的目录名:只能含小写字母、数字、短横线(如 "summarize-doc")。
    description 是技能描述,决定 LLM 何时使用该技能 —— 必须写清"什么场景下用"。
    content 是 SKILL.md 的正文(Markdown 指令),不要包含 YAML 头,
            函数会自动加上 frontmatter。

    Args:
        name: 技能名,kebab-case,如 "translate-doc"
        description: 一句话技能描述,含使用场景
        content: 技能正文(Markdown),给 LLM 看的执行流程
    '''
    # 校验 name 合法性(防路径穿越 / 非法字符)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name or ""):
        return f"❌ 技能名非法:{name}(只能小写字母/数字/短横线)"
    if not description.strip() or not content.strip():
        return "❌ description 和 content 都不能为空"

    skill_dir = os.path.join(SKILLS_DIR, name)
    skill_file = os.path.join(skill_dir, "SKILL.md")
    if os.path.exists(skill_file):
        return f"⚠️ 技能 {name} 已存在,如需覆盖请人工修改文件(避免 agent 误覆盖)"

    os.makedirs(skill_dir, exist_ok=True)
    # 自动拼 frontmatter + 正文
    full = (
        "---\n"
        f"name: {name}\n"
        f'description: "{description}"\n'   # 带引号防 YAML 解析问题
        "---\n\n"
        f"{content.strip()}\n"
    )
    with open(skill_file, "w", encoding="utf-8") as f:
        f.write(full)
    return f"✅ 技能 {name} 已写入 {skill_file}\n请调用 reload_skills() 让它生效。"


@tool
def reload_skills() -> str:
    '''重新扫描 skills 目录,让刚创建或修改的技能立即生效(本次会话即可使用)。
    通常在 write_skill 之后调用。'''
    return skill_loader.reload()
```

> **两个安全设计**:
> 1. `name` 正则校验 `[a-z0-9-]+`,防 `../` 路径穿越(否则 agent 写 `name="../../../etc/passwd"` 就坏了)。
> 2. 已存在的 skill **不允许 agent 覆盖**(返回提示要人工改)——防止 agent 把你精心写的 skill 误覆盖掉。这是"自我生长"和"安全"的平衡点。

#### 步骤 C:把新工具注册进 Tool_Agent

**文件**:`agent-system/agents/tools/ToolAgent_tools.py`

**做什么**:在 `tools` 注册表里加上两个新工具(步骤 6 改动 1 的基础上再加)。

```python
from tools.skill_tools import (
    load_skill, read_skill_reference,
    write_skill, reload_skills,   # ← 新增
)

tools = [
    read_file, write_file, web_search,
    add_scheduled_job, get_scheduled_job, get_task_result,
    cancel_scheduled_job, pause_scheduled_job, resume_scheduled_job,
    extract_pdf_text, extract_docx_text, extract_excel_sheets,
    load_skill, read_skill_reference,
    write_skill, reload_skills,    # ← 新增:元能力
]
```

#### 步骤 D:写 create-skill 这个元 skill 本身

**文件**:`agent-system/skills/create-skill/SKILL.md`(新建)

这是教 LLM"怎么造 skill"的手册。注意它造的是**普通 skill 的模板**,完全照搬 Claude Code 格式:

```markdown
---
name: create-skill
description: 创建新的技能(skill)。当用户要求"做一个能 XX 的技能""把某个流程固化成技能"、
  或发现某类任务反复出现、值得沉淀成可复用技能时使用。
  创建后技能会立即生效。
allowed-tools: write_skill reload_skills
---

# 创建技能

你的任务是帮用户创建一个新的技能(skill),写完后让它立即生效。

## 判定:什么时候该造 skill

适合做成 skill 的情况:
- 用户描述了一套**可复用的工作流程**(如"每次解析合同都要先抽条款再标风险")
- 某类任务**反复出现**,每次都手动编排很烦
- 需要把"多个工具的组合用法"沉淀下来

**不适合做 skill 的情况**(直接拒绝,别硬造):
- 一次性、不会再用的任务
- 单个工具就能搞定的事(那不是 skill,直接用工具)
- 涉及删数据、花钱、发邮件等高危操作(这种不该让 agent 自动固化成技能)

## 造 skill 的流程

1. **和用户对齐**:先复述你理解的技能目标("我理解你要一个能 X 的技能,用于 Y 场景,对吗?")。目标不清就追问,别瞎造。
2. **起名字**:kebab-case(小写字母+短横线),语义清晰,如 `summarize-meeting`。
3. **写 description(最关键)**:必须包含"**什么场景下用**",不要只写"它是什么"。
   - ❌ 差:"总结文档的技能"
   - ✅ 好:"总结长文档的要点。当用户要求总结/提炼/概述一个较长的文档(txt/word/pdf)时使用。"
4. **写正文 content**:用 markdown 写执行流程,结构建议:
   - `# 技能名` 标题
   - `## 执行流程`(分步骤)
   - `## 注意事项 / 常见坑`
   - 正文里引用已有的底层工具名(如 read_file、extract_pdf_text),让造出的技能知道能调什么
5. **落盘 + 生效**:调 `write_skill(name, description, content)` 写文件,然后**必须**调 `reload_skills()` 让它立即生效。
6. **告诉用户**:回报创建了什么技能、什么场景能用、立刻可用。

## SKILL.md 格式要求

你写的 content 只是正文,frontmatter(YAML 头)由 write_skill 自动添加,你不要自己写 `---`。正文遵循上面的结构。

## 示例

用户:"我经常要把会议纪要转成待办,帮我做个技能。"
你的动作:
1. 确认目标(会议纪要→结构化待办列表)
2. name = "meeting-to-todos"
3. description = "把会议纪要转成待办事项列表。当用户要求从会议记录/纪要中抽取待办、行动项、责任人时使用。"
4. content 写清流程(读纪要→识别行动项→抽责任人/截止时间→输出待办表)
5. 调 write_skill(...) → 调 reload_skills()
6. 回复:"已创建技能 meeting-to-todos,现在就能用了。"

## 禁止

- 不要覆盖已存在的技能(write_skill 会拦截,但你也不该主动尝试)。
- 不要造没有明确使用场景的技能(描述含糊 = 永远不会被正确触发)。
- 不要在技能正文里写需要人工填的占位符;技能要能独立执行。
```

> 注意这个 SKILL.md 自己也遵循了"描述写场景、正文写流程、有示例、有禁止项"——**它本身就是个好 skill 的范例**。LLM 照着它造出来的 skill,天然质量高。

#### 步骤 E:验证元能力

重启后端后,启动日志应看到 **2 个 skill**(parse-document + create-skill)。

测试:
```
用户:"我经常要把英文文档翻译成中文,帮我做个技能。"
```
预期:
1. Tool_Agent 匹配到 `create-skill` → 调 `load_skill("create-skill")` 读手册
2. LLM 按手册确认目标、起名 `translate-doc`、写 description 和 content
3. 调 `write_skill("translate-doc", "翻译英文文档...", "<流程正文>")` → 文件落盘
4. 调 `reload_skills()` → 后端日志显示"已加载 3 个 skill: [parse-document, create-skill, translate-doc]"
5. LLM 回复用户:"已创建 translate-doc 技能,现在就能用。"

**然后立刻再发一条**:"用 translate-doc 技能翻译这个文件" —— 新技能当场可用,无需重启。

### 7.4 这个设计的精妙之处

1. **完全自举**:create-skill 是普通 skill,造出的也是普通 skill,同一套机制,无特殊代码路径。
2. **立即生效**:`reload_skills` 让"写文件→当次可用"闭环,体感是"agent 自己学会了新能力"。
3. **安全护栏**:name 正则防路径穿越、禁止覆盖现有 skill、手册里教 LLM 拒绝高危固化。
4. **可进化**:以后想优化"造 skill 的质量",只改 create-skill/SKILL.md 这一个文件,所有未来造的 skill 都受益。

### 7.5 进阶玩法(可选)

- **版本管理**:把 `skills/` 纳入 git,agent 造的 skill 有 commit 历史,可回溯、可 diff。
- **skill 沙箱**:造出的 skill 默认 `disable-model-invocation: true`(只能用户显式 `/name` 触发),积累一定使用后再人工"转正"为自动触发。这样防 agent 造出一堆低质量 skill 污染清单。
- **skill 审计日志**:write_skill 时记一条日志(谁、何时、造了什么),方便回顾 agent 的"学习轨迹"。
- **删除/禁用 skill**:再加一个 `disable_skill(name)` 工具,把 skill 移到 `skills/.disabled/`,reload 后就不再加载。

---

## 附:文件清单(本次新增/改动)

| 文件 | 操作 | 说明 |
|---|---|---|
| `requirements.txt` | 改 | 加 `openpyxl==3.1.5` |
| `skills/parse-document/SKILL.md` | 新增 | 文档解析技能指令 |
| `skills/parse-document/reference/format-strategy.md` | 新增 | 详细策略(二级披露) |
| `skills/skill_loader.py` | 新增 | SkillLoader(扫描/缓存/加载)+ reload 方法(第7节) |
| `agents/tools/doc_parse_tools.py` | 新增 | pdf/word/excel 解析 @tool |
| `agents/tools/skill_tools.py` | 新增 | load_skill / read_skill_reference / **write_skill / reload_skills**(第7节) |
| `agents/tools/ToolAgent_tools.py` | 改 | 注册所有新工具(含元能力工具) |
| `agents/define/define_prompt.py` | 改 | tool_llm_prompt 拼 skill 清单 |
| `agents/ToolAgent.py` | 不用改 | prompt 类型没变 |
| `skills/create-skill/SKILL.md` | 新增(第7节) | 元技能:教 agent 怎么造 skill |

> 第 7 节是在第 1~6 节基础上的**增量**。跑通基础 skill 机制后,再加这节就能让 agent 自我生长。两节共用同一个 SkillLoader 和 skill_tools.py。
```
