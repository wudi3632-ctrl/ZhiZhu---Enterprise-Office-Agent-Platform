"""
原型文档生成器
输出：Agentic_AI/docs/ 下的 4 个 .docx + 配套图片
用途：作为知识库 ingest 脚本的输入源，向量化后写入 Milvus knowledge_base collection

每篇文档严格对齐 RetrievedDoc schema：
  doc_title / section / doc_type / version / updated_at / chunk_index / source_path / text
章节正文 500-800 字（对齐 bge-large-zh-v1.5 的 1024 token embedding 上限）

依赖：python-docx, matplotlib, Pillow
"""
import os
from pathlib import Path
from datetime import datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import matplotlib.font_manager as fm

from docx import Document
from docx.shared import Pt, Cm, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

# ─────────────────────────────────────────────
# 全局路径 & 字体
# ─────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent  # agents/
DOCS_DIR = BASE_DIR / "docs"
IMG_DIR = DOCS_DIR / "images"
DOCS_DIR.mkdir(parents=True, exist_ok=True)
IMG_DIR.mkdir(parents=True, exist_ok=True)

# matplotlib 中文字体（Windows: Microsoft YaHei；Linux/Mac 需自行替换）
_CN_FONTS = ["Microsoft YaHei", "SimHei", "Arial Unicode MS", "DejaVu Sans"]
_available = {f.name for f in fm.fontManager.ttflist}
CN_FONT = next((f for f in _CN_FONTS if f in _available), _CN_FONTS[0])
plt.rcParams["font.sans-serif"] = [CN_FONT]
plt.rcParams["axes.unicode_minus"] = False

# 配色（企业蓝调）
COLOR_PRIMARY = "#1F4E79"
COLOR_ACCENT = "#2E75B6"
COLOR_LIGHT = "#DEEBF7"
COLOR_WARN = "#C00000"
COLOR_OK = "#548235"


# ─────────────────────────────────────────────
# 通用 matplotlib 工具
# ─────────────────────────────────────────────
def _new_fig(w=10, h=5):
    fig, ax = plt.subplots(figsize=(w, h))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    return fig, ax


def _box(ax, x, y, w, h, text, fc=COLOR_LIGHT, ec=COLOR_PRIMARY, fontsize=11, weight="normal"):
    box = FancyBboxPatch((x, y), w, h,
                         boxstyle="round,pad=0.5,rounding_size=2",
                         linewidth=1.5, edgecolor=ec, facecolor=fc)
    ax.add_patch(box)
    ax.text(x + w / 2, y + h / 2, text,
            ha="center", va="center", fontsize=fontsize, weight=weight, wrap=True)


def _arrow(ax, x1, y1, x2, y2, color=COLOR_PRIMARY):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2),
                                 arrowstyle="->", mutation_scale=15,
                                 linewidth=1.5, color=color))


def _save(fig, name):
    path = IMG_DIR / name
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


# ─────────────────────────────────────────────
# 图 1：组织架构图（员工手册用）
# ─────────────────────────────────────────────
def gen_org_chart():
    fig, ax = _new_fig(12, 6)
    ax.set_title("图1-1  公司组织架构图", fontsize=14, weight="bold", color=COLOR_PRIMARY, pad=15)
    # L1 CEO
    _box(ax, 40, 80, 20, 10, "总经理\n(CEO)", fc=COLOR_PRIMARY, ec=COLOR_PRIMARY,
         fontsize=12, weight="bold")
    for ax_obj in ax.texts:
        ax_obj.set_color("white" if "总经理" in ax_obj.get_text() else "black")
    # 修正：L1 文字白色（重画）
    ax.texts[-1].set_color("white")

    # L2 三大中心
    l2 = [("技术中心\n(CTO)", 10), ("运营中心\n(COO)", 40), ("财务中心\n(CFO)", 70)]
    for txt, x in l2:
        _box(ax, x, 55, 20, 10, txt, fc=COLOR_ACCENT, ec=COLOR_PRIMARY, fontsize=11, weight="bold")
        ax.texts[-1].set_color("white")
        _arrow(ax, 50, 80, x + 10, 65)

    # L3 部门
    l3 = [
        ("研发部", 0), ("产品部", 12), ("HR部", 28), ("行政部", 40),
        ("市场部", 52), ("财务部", 70), ("采购部", 82)
    ]
    parents = [0, 0, 1, 1, 1, 2, 2]
    for (txt, x), pidx in zip(l3, parents):
        _box(ax, x, 30, 10, 8, txt, fc=COLOR_LIGHT, ec=COLOR_ACCENT, fontsize=10)
        px = l2[pidx][1] + 10
        _arrow(ax, px, 55, x + 5, 38)

    ax.text(50, 18, "（图例：白底为一级部门，浅蓝为下属执行部门）",
            ha="center", fontsize=9, color="gray", style="italic")
    return _save(fig, "org_chart.png")


# ─────────────────────────────────────────────
# 图 2：薪资结构饼图（HR 政策用）
# ─────────────────────────────────────────────
def gen_salary_pie():
    fig, ax = plt.subplots(figsize=(8, 6))
    sizes = [65, 15, 10, 6, 4]
    labels = ["基本工资\n65%", "绩效奖金\n15%", "社保公积金\n10%", "津贴补贴\n6%", "年终奖\n4%"]
    colors = [COLOR_PRIMARY, COLOR_ACCENT, COLOR_OK, "#E97132", COLOR_WARN]
    wedges, texts = ax.pie(sizes, labels=labels, colors=colors, startangle=90,
                           wedgeprops=dict(edgecolor="white", linewidth=2),
                           textprops=dict(fontsize=10, color="#333"))
    ax.set_title("图3-1  标准薪资结构占比（P3-P5 职级）",
                 fontsize=13, weight="bold", color=COLOR_PRIMARY, pad=15)
    return _save(fig, "salary_structure.png")


# ─────────────────────────────────────────────
# 图 3：报销流程图（行政通知用）
# ─────────────────────────────────────────────
def gen_reimbursement_flow():
    fig, ax = _new_fig(12, 5)
    ax.set_title("图3-1  费用报销审批流程图", fontsize=14, weight="bold",
                 color=COLOR_PRIMARY, pad=15)
    steps = [
        (3, "员工\n填写单据", COLOR_LIGHT),
        (20, "直属主管\n初审", COLOR_LIGHT),
        (38, "部门负责人\n审批", COLOR_LIGHT),
        (56, "财务复核", COLOR_LIGHT),
        (73, "出纳付款", COLOR_OK),
        (88, "归档", COLOR_PRIMARY),
    ]
    for i, (x, txt, fc) in enumerate(steps):
        _box(ax, x, 50, 12, 14, txt, fc=fc, fontsize=10, weight="bold")
        if fc == COLOR_PRIMARY:
            ax.texts[-1].set_color("white")
        if i > 0:
            _arrow(ax, steps[i - 1][0] + 12, 57, x, 57)

    # 金额分支说明
    ax.text(44, 30, "★ 金额分支规则：",
            fontsize=11, weight="bold", color=COLOR_WARN)
    ax.text(44, 22, "• 单笔 ≤ 2,000元：主管审 → 财务付款",
            fontsize=10, color="#333")
    ax.text(44, 14, "• 单笔 2,001-10,000元：主管 → 部门负责人 → 财务",
            fontsize=10, color="#333")
    ax.text(44, 6, "• 单笔 > 10,000元：另需总经理签字",
            fontsize=10, color="#333")
    return _save(fig, "reimbursement_flow.png")


# ─────────────────────────────────────────────
# 图 4：入职流程时间轴（新员工入职指南用）
# ─────────────────────────────────────────────
def gen_onboarding_timeline():
    fig, ax = plt.subplots(figsize=(12, 5))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 50)
    ax.axis("off")
    ax.set_title("图2-1  新员工入职流程时间轴",
                 fontsize=14, weight="bold", color=COLOR_PRIMARY, pad=15)

    # 主时间轴
    ax.add_patch(FancyArrowPatch((5, 30), (95, 30), arrowstyle="->",
                                 mutation_scale=20, linewidth=2, color=COLOR_PRIMARY))
    milestones = [
        (10, "Day -7", "Offer 发放\n背景调查", COLOR_LIGHT),
        (25, "Day -3", "寄送入职须知\n确认报到地点", COLOR_LIGHT),
        (42, "Day 1", "办理入职手续\nIT 设备领取", COLOR_ACCENT),
        (60, "Day 2-7", "岗前培训\n导师对接", COLOR_ACCENT),
        (78, "Week 2-4", "业务上手\n阶段性目标", COLOR_LIGHT),
        (92, "Month 3", "试用期考核\n转正评审", COLOR_OK),
    ]
    for x, label, desc, fc in milestones:
        # 节点
        circ = plt.Circle((x, 30), 3, color=fc, ec=COLOR_PRIMARY, linewidth=2)
        ax.add_patch(circ)
        # 时间标签
        ax.text(x, 38, label, ha="center", fontsize=10, weight="bold", color=COLOR_PRIMARY)
        # 描述
        ax.text(x, 20, desc, ha="center", fontsize=9, color="#333")
    return _save(fig, "onboarding_timeline.png")


# ─────────────────────────────────────────────
# 图 5：考勤折线图（员工手册用，月度迟到统计示例）
# ─────────────────────────────────────────────
def gen_attendance_chart():
    fig, ax = plt.subplots(figsize=(9, 5))
    months = ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"]
    late = [12, 8, 15, 10, 9, 7, 6, 11, 14, 8, 9, 6]
    early = [4, 3, 5, 3, 2, 2, 1, 4, 5, 3, 2, 1]
    ax.plot(months, late, marker="o", linewidth=2, color=COLOR_WARN, label="迟到人次")
    ax.plot(months, early, marker="s", linewidth=2, color=COLOR_ACCENT, label="早退人次")
    ax.set_xlabel("月份", fontsize=11)
    ax.set_ylabel("人次", fontsize=11)
    ax.set_title("图2-1  全公司月度考勤异常统计（示例数据）",
                 fontsize=13, weight="bold", color=COLOR_PRIMARY, pad=15)
    ax.legend(fontsize=10, loc="upper right")
    ax.grid(True, alpha=0.3)
    ax.set_ylim(0, 20)
    return _save(fig, "attendance_stats.png")


# ─────────────────────────────────────────────
# docx 通用样式工具
# ─────────────────────────────────────────────
def _set_cn_font(run, font_name="Microsoft YaHei", size=None, bold=None, color=None):
    run.font.name = font_name
    r = run._element
    rPr = r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.append(rFonts)
    rFonts.set(qn("w:eastAsia"), font_name)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = RGBColor(*color)


def add_heading_cn(doc, text, level=1):
    """支持中文的标题"""
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = p.add_run(text)
    sizes = {1: 18, 2: 15, 3: 13}
    _set_cn_font(run, size=sizes.get(level, 12), bold=True, color=(0x1F, 0x4E, 0x79))
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(6)
    return p


def add_para(doc, text, size=10.5, bold=False, color=None, align="left", indent_first=True):
    """正文段落（中文首行缩进）"""
    p = doc.add_paragraph()
    p.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT,
                   "center": WD_ALIGN_PARAGRAPH.CENTER,
                   "right": WD_ALIGN_PARAGRAPH.RIGHT}[align]
    run = p.add_run(text)
    _set_cn_font(run, size=size, bold=bold, color=color)
    if indent_first:
        p.paragraph_format.first_line_indent = Pt(21)  # 2 字符缩进
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.4
    return p


def add_table(doc, headers, rows, col_widths=None):
    """带表头样式的表格"""
    t = doc.add_table(rows=1 + len(rows), cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.style = "Light Grid Accent 1"
    # 表头
    for i, h in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(h)
        _set_cn_font(run, size=10.5, bold=True, color=(0xFF, 0xFF, 0xFF))
        # 表头底色
        tcPr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:fill"), "1F4E79")
        tcPr.append(shd)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    # 数据行
    for ri, row in enumerate(rows, 1):
        for ci, val in enumerate(row):
            cell = t.rows[ri].cells[ci]
            cell.text = ""
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(str(val))
            _set_cn_font(run, size=10)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    # 列宽
    if col_widths:
        for row in t.rows:
            for i, w in enumerate(col_widths):
                row.cells[i].width = Cm(w)
    return t


def add_image(doc, img_path, caption=None, width_cm=15):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    run.add_picture(str(img_path), width=Cm(width_cm))
    if caption:
        cap = doc.add_paragraph()
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = cap.add_run(caption)
        _set_cn_font(r, size=9, color=(0x80, 0x80, 0x80))
        cap.paragraph_format.space_after = Pt(8)


def add_cover(doc, title, subtitle, version, updated_at, doc_no):
    """标准封面"""
    # 顶部空白
    for _ in range(6):
        doc.add_paragraph()
    # 主标题
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(title)
    _set_cn_font(r, size=28, bold=True, color=(0x1F, 0x4E, 0x79))
    # 副标题
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(subtitle)
    _set_cn_font(r, size=16, color=(0x2E, 0x75, 0xB6))
    # 信息条
    for _ in range(4):
        doc.add_paragraph()
    info = [
        ("文件编号", doc_no),
        ("版本号", version),
        ("发布日期", updated_at),
        ("生效日期", updated_at),
        ("发布部门", "人力资源部"),
    ]
    t = doc.add_table(rows=len(info), cols=2)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, (k, v) in enumerate(info):
        c1, c2 = t.rows[i].cells
        c1.text = ""
        c2.text = ""
        r1 = c1.paragraphs[0].add_run(k)
        _set_cn_font(r1, size=11, bold=True)
        r2 = c2.paragraphs[0].add_run(v)
        _set_cn_font(r2, size=11)
        c1.width = Cm(4)
        c2.width = Cm(8)
    doc.add_page_break()


def set_doc_default_font(doc):
    style = doc.styles["Normal"]
    style.font.name = "Microsoft YaHei"
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    style.font.size = Pt(10.5)


# ═════════════════════════════════════════════
# 文档 1：员工手册V2.3.docx
# ═════════════════════════════════════════════
def build_employee_handbook(org_img, attend_img):
    doc = Document()
    set_doc_default_font(doc)
    # 页边距
    for s in doc.sections:
        s.left_margin = Cm(2.5)
        s.right_margin = Cm(2.5)
        s.top_margin = Cm(2.5)
        s.bottom_margin = Cm(2.5)

    add_cover(doc, "员工手册",
              "Employee Handbook",
              "V2.3", "2024-03-15", "HR-POL-001")

    # 第一章 总则
    add_heading_cn(doc, "第一章  总则", 1)
    add_heading_cn(doc, "第一条  目的与适用范围", 2)
    add_para(doc, "本手册旨在明确公司与员工之间的权利义务关系，规范员工行为，保障员工合法权益，"
                  "促进公司健康持续发展。本手册适用于公司全体正式员工、试用期员工、实习生及劳务派遣人员，"
                  "外籍员工及兼职员工参照执行。本手册由人力资源部负责解释与修订，"
                  "自 2024 年 3 月 15 日起施行，原 V2.2 版本同时废止。")
    add_para(doc, "公司全称为「智助科技有限公司」（以下简称「公司」），注册资本 5,000 万元人民币，"
                  "主营业务涵盖人工智能软件开发、企业级智能体解决方案、知识管理平台及相关咨询服务。"
                  "公司总部位于北京，在上海、深圳、成都设有研发中心。")
    add_heading_cn(doc, "第二条  公司愿景与价值观", 2)
    add_para(doc, "公司愿景：「让每个组织都拥有自己的智能助手」。公司核心价值观包含四项："
                  "客户第一、诚实守信、追求卓越、协同共赢。员工应将价值观融入日常工作，"
                  "在决策与行为中体现价值导向，主动承担社会责任。")

    # 第二章 考勤管理
    add_heading_cn(doc, "第二章  考勤管理", 1)
    add_heading_cn(doc, "第三条  工作时间", 2)
    add_para(doc, "公司实行标准工时制。每周工作 5 天，周一至周五，"
                  "每日工作 8 小时。具体上下班时间为：上午 09:00-12:00，下午 13:30-18:00，"
                  "午休时间为 12:00-13:30。研发中心实行弹性工作制，"
                  "可在 08:30-10:00 之间自由到岗，但需保证每日核心工时（10:00-12:00, 14:00-17:00）在岗。")
    add_heading_cn(doc, "第四条  打卡规定", 2)
    add_para(doc, "员工每日上下班须通过公司指纹/人脸识别门禁系统或企业微信移动端打卡，"
                  "每日 4 次（上班、午休开始、午休结束、下班）。漏打卡需在 24 小时内由直属主管补签确认，"
                  "每月补签次数不得超过 3 次。连续 3 个工作日未打卡且未办理请假手续的，按旷工处理。")
    add_heading_cn(doc, "第五条  迟到、早退与旷工", 2)
    add_table(doc,
              ["情形", "定义", "扣罚标准", "备注"],
              [
                  ["迟到", "上班打卡晚于 09:10", "每次扣 50 元", "月度累计 3 次及以上者额外扣绩效 5 分"],
                  ["严重迟到", "上班打卡晚于 09:30", "每次扣 100 元", "同时计入绩效负面清单"],
                  ["早退", "下班打卡早于 17:50", "每次扣 50 元", "需提前办手续否则视为早退"],
                  ["旷工", "未打卡且未请假", "扣除当日双倍工资", "连续旷工 3 天或年度累计 5 天可解除劳动合同"],
              ],
              col_widths=[2.5, 4.5, 4, 5])
    add_image(doc, attend_img, caption="图2-1  全公司月度考勤异常人次趋势（示例数据）")

    # 第三章 年假
    add_heading_cn(doc, "第三章  年假制度", 1)
    add_heading_cn(doc, "第六条  年假标准", 2)
    add_para(doc, "年假是公司给予员工的重要福利之一。年假按社会工龄累计计算，"
                  "新入职员工按当年剩余月份折算，公式为（当年度剩余日历天数 ÷ 365）× 全年应享受年假天数，"
                  "不足 1 天的部分不计。年假可在当年度内分一次或多次使用，"
                  "原则上每次请假不超过 5 个工作日，超过 5 天的需提前 15 个工作日申请。")
    add_table(doc,
              ["社会工龄", "年假天数（工作日）", "备注"],
              [
                  ["工龄 < 1 年", "5 天", "当年入职按月折算"],
                  ["1 年 ≤ 工龄 < 3 年", "5 天", "公司额外赠送 1 天春节福利假"],
                  ["3 年 ≤ 工龄 < 10 年", "10 天", "—"],
                  ["10 年 ≤ 工龄 < 20 年", "15 天", "—"],
                  ["工龄 ≥ 20 年", "20 天", "需提供累计工龄证明"],
              ],
              col_widths=[4, 5, 7])
    add_heading_cn(doc, "第七条  年假使用规则", 2)
    add_para(doc, "年假须在当年 1 月 1 日至 12 月 31 日内使用，过期未使用的部分自动清零，"
                  "不结转到下一年度，不折现补偿。如因公司业务原因未能安排休假的，"
                  "经部门负责人与 HR 共同确认，可结转至次年 3 月 31 日前使用。"
                  "员工离职时尚未使用的年假，按日工资的 300% 折现结算。")
    add_para(doc, "年假申请流程：员工在企业微信 OA 系统「请假」模块提交 → 直属主管审批 → "
                  "HR 备案 → 系统自动扣减余额。3 天及以下由主管直接审批，"
                  "3 天以上需部门负责人加签。")

    # 第四章 加班管理
    add_heading_cn(doc, "第四章  加班管理", 1)
    add_heading_cn(doc, "第八条  加班分类", 2)
    add_para(doc, "加班分为三类：工作日延时加班（工作日 18:00 后继续工作）、"
                  "休息日加班（周六、日加班）、法定节假日加班（国务院规定的 11 天节假日）。"
                  "加班须事前申请，经直属主管书面或企业微信审批通过后方可认定为有效加班。"
                  "未经审批的自行延时工作不计入加班。")
    add_table(doc,
              ["加班类型", "补偿方式", "标准"],
              [
                  ["工作日延时", "调休 或 加班费", "1.5 倍时薪，调休 1:1"],
                  ["休息日加班", "调休（优先）或 加班费", "2 倍时薪，调休 1:1.5"],
                  ["法定节假日", "加班费（不可调休）", "3 倍时薪"],
              ],
              col_widths=[4, 5, 6])
    add_heading_cn(doc, "第九条  调休规则", 2)
    add_para(doc, "调休应在加班发生之日起 3 个月内使用完毕，超过 3 个月未休的，"
                  "按 1.5 倍时薪折算加班费自动结算。调休最小单位为 0.5 天，"
                  "调休期间不计入年假余额。员工离职时未使用的调休余额按日工资 200% 折现补偿。")

    # 第五章 福利
    add_heading_cn(doc, "第五章  福利待遇", 1)
    add_heading_cn(doc, "第十条  社保与公积金", 2)
    add_para(doc, "公司依法为所有正式员工缴纳「五险二金」：养老保险、医疗保险、失业保险、"
                  "工伤保险、生育保险，以及住房公积金和企业年金。"
                  "缴纳基数按员工上年度月平均工资确定，下限为当地社平工资 60%，"
                  "上限为当地社平工资 300%。新入职员工按合同约定工资作为缴纳基数。")
    add_table(doc,
              ["险种", "公司缴纳比例", "个人缴纳比例", "备注"],
              [
                  ["养老", "16%", "8%", "—"],
                  ["医疗", "9.8%", "2%", "含生育 0.8%"],
                  ["失业", "0.5%", "0.5%", "—"],
                  ["工伤", "0.2%", "0%", "按行业风险浮动"],
                  ["住房公积金", "12%", "12%", "双边各 12%"],
                  ["企业年金", "8%", "4%", "转正后参加"],
              ],
              col_widths=[3, 3.5, 3.5, 5])
    add_heading_cn(doc, "第十一条  其他福利", 2)
    add_para(doc, "公司提供以下附加福利：① 免费早餐（08:30-09:30 餐厅）；"
                  "② 节日福利（春节、端午、中秋、生日各 500 元等值礼品）；"
                  "③ 年度体检（每年 9 月，1,500 元/人标准）；"
                  "④ 团建经费（2,000 元/人/年，由部门统一安排）；"
                  "⑤ 子女教育补贴（义务教育阶段 3,000 元/年）；"
                  "⑥ 通讯补贴（200 元/月，随工资发放）。")
    add_image(doc, org_img, caption="图1-1  公司组织架构图（用于跨部门协作参照）")

    # 第六章 行为规范
    add_heading_cn(doc, "第六章  行为规范", 1)
    add_heading_cn(doc, "第十二条  着装要求", 2)
    add_para(doc, "员工着装应得体、整洁，符合职业身份。周一至周四要求商务休闲装，"
                  "周五可着便装（Casual Friday）。下列着装禁止：拖鞋、短裤（除夏季团建外）、"
                  "背心、印有违规文字或图案的服装。客户拜访、商务接待须着正装（西服/套装）。")
    add_heading_cn(doc, "第十三条  保密义务", 2)
    add_para(doc, "员工在职期间及离职后 2 年内，对公司商业秘密、技术资料、客户信息、"
                  "财务数据、未公开的战略规划等保密信息承担保密义务。"
                  "违反保密义务的，公司有权立即解除劳动合同，并要求赔偿实际损失；"
                  "涉嫌犯罪的，移送司法机关。员工入职时须签署《保密与知识产权转让协议》，"
                  "离职时须办理保密材料交接清单。")

    # 附则
    add_heading_cn(doc, "附则", 1)
    add_para(doc, "本手册由人力资源部负责修订，每两年修订一次。"
                  "本手册的解释权归公司人力资源部所有。本手册自 2024 年 3 月 15 日起施行。")

    out = DOCS_DIR / "员工手册V2.3.docx"
    doc.save(out)
    print(f"[OK] {out.name}  ({out.stat().st_size // 1024} KB)")
    return out


# ═════════════════════════════════════════════
# 文档 2：HR政策2024版.docx
# ═════════════════════════════════════════════
def build_hr_policy(salary_img):
    doc = Document()
    set_doc_default_font(doc)
    for s in doc.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Cm(2.5)

    add_cover(doc, "HR 政策", "Human Resources Policy",
              "2024版", "2024-01-10", "HR-POL-2024")

    # 第一章 入职管理
    add_heading_cn(doc, "第一章  入职管理", 1)
    add_heading_cn(doc, "第一条  入职前提", 2)
    add_para(doc, "候选人须通过公司面试评估、背景调查（关键岗位）及体检，"
                  "并完成 Offer 接收确认后方可办理入职。Offer 自发放之日起 5 个工作日内有效，"
                  "逾期未确认视为放弃。入职时间由 HR 与候选人协商确定，原则上不晚于 Offer 接收后 30 天。")
    add_heading_cn(doc, "第二条  入职所需材料", 2)
    add_table(doc,
              ["材料名称", "原件/复印件", "用途", "备注"],
              [
                  ["身份证", "原件 + 复印件 2 份", "身份核验", "正反面复印"],
                  ["学历学位证书", "原件 + 复印件 1 份", "学历核验", "学信网可查"],
                  ["上一家单位离职证明", "原件", "劳动关系核验", "加盖原单位公章"],
                  ["近期 1 寸免冠照片", "纸质 4 张 + 电子版", "工牌、档案", "白底"],
                  ["体检报告", "原件", "健康状况", "三甲医院近 3 个月内"],
                  ["银行卡", "复印件 1 份", "工资发放", "工行/建行/招行优先"],
                  ["户口本首页及本人页", "复印件 1 份", "社保公积金", "—"],
              ],
              col_widths=[4.5, 3.5, 4, 4])
    add_heading_cn(doc, "第三条  入职流程", 2)
    add_para(doc, "Day-7：HR 邮寄《入职通知书》及《入职须知》，候选人确认报到时间地点；"
                  "Day-1：IT 部门准备工位、电脑、邮箱账号，行政部门准备办公用品；"
                  "Day 1 上午 09:30：员工到人力资源部报到，提交材料、签署劳动合同、"
                  "领取员工卡、办理门禁；上午 10:30：IT 部门进行系统使用培训；"
                  "上午 11:30：部门主管及导师接洽；下午 14:00：HR 主持新员工欢迎会；"
                  "下午 16:00：导师陪同参观公司。")

    # 第二章 试用期
    add_heading_cn(doc, "第二章  试用期规定", 1)
    add_heading_cn(doc, "第四条  试用期长度", 2)
    add_table(doc,
              ["合同期限", "试用期长度", "试用期薪资", "转正条件"],
              [
                  ["1 年以下", "1 个月", "正式工资 100%", "完成岗前培训"],
                  ["1-3 年", "2 个月", "正式工资 100%", "导师评估合格"],
                  ["3 年以上/无固定期", "6 个月", "正式工资 100%", "通过试用期考核"],
              ],
              col_widths=[3.5, 3, 4, 5.5])
    add_heading_cn(doc, "第五条  转正流程", 2)
    add_para(doc, "试用期结束前 15 天，员工须通过 OA 系统提交《转正申请表》，"
                  "附试用期工作总结。直属主管填写评估意见，部门负责人审批，HR 复核后办理转正手续。"
                  "试用期表现突出者可申请提前转正（最短不少于约定试用期 50%）。"
                  "试用期不符合录用条件的，公司可在试用期届满前书面通知解除合同。")

    # 第三章 薪资
    add_heading_cn(doc, "第三章  薪资管理", 1)
    add_heading_cn(doc, "第六条  薪资结构", 2)
    add_para(doc, "公司采用「基本工资 + 绩效奖金 + 津贴补贴 + 年终奖」四元结构。"
                  "基本工资占 65%，每月固定发放；绩效奖金占 15%，按季度考核结果发放；"
                  "津贴补贴占 6%，含通讯补贴、餐补、交通补贴；年终奖占 4%，"
                  "根据公司业绩与个人年度考核结果，于次年 1 月底发放。"
                  "社保公积金个人承担部分由公司代扣代缴。")
    add_image(doc, salary_img, caption="图3-1  P3-P5 职级标准薪资结构占比")
    add_heading_cn(doc, "第七条  薪级体系", 2)
    add_table(doc,
              ["职级", "岗位定位", "月薪范围（元）", "对应职称"],
              [
                  ["P1", "初级专员", "8,000 - 12,000", "助理工程师"],
                  ["P2", "中级专员", "12,000 - 18,000", "工程师"],
                  ["P3", "高级专员", "18,000 - 28,000", "高级工程师"],
                  ["P4", "资深专家", "28,000 - 45,000", "主任工程师"],
                  ["P5", "技术骨干", "45,000 - 65,000", "首席工程师"],
                  ["M1", "主管", "25,000 - 35,000", "团队负责人"],
                  ["M2", "经理", "35,000 - 55,000", "部门副职"],
                  ["M3", "高级经理", "55,000 - 80,000", "部门负责人"],
              ],
              col_widths=[2, 3.5, 5, 4])
    add_heading_cn(doc, "第八条  调薪机制", 2)
    add_para(doc, "公司每年 4 月进行年度普调，调薪幅度根据公司业绩与个人考核结果确定："
                  "A 级（前 20%）：调薪 15-25%；B 级（次 60%）：调薪 8-15%；"
                  "C 级（后 20%）：调薪 0-5%；D 级（末位 5%）：不调薪并启动改进计划。"
                  "特殊调薪（如晋升、岗位变动）可在变动生效月份随工资一并执行，"
                  "需部门负责人与 HRBP 联合提名，HR 总监审批。")

    # 第四章 晋升
    add_heading_cn(doc, "第四章  晋升机制", 1)
    add_heading_cn(doc, "第九条  双通道晋升", 2)
    add_para(doc, "公司设置「管理通道（M）」与「专业通道（P）」双晋升路径，"
                  "两条通道薪资待遇对等（如 P5 ≈ M3）。员工可根据个人特长选择发展方向，"
                  "也可在通道间转换（每年 1 月开放转换申请）。技术岗位鼓励走 P 通道，"
                  "避免「彼得原理」式晋升导致的资源错配。")
    add_heading_cn(doc, "第十条  晋升评审周期", 2)
    add_table(doc,
              ["评审类型", "周期", "开放窗口", "生效月份"],
              [
                  ["年度晋升", "每年一次", "每年 9 月", "次年 1 月"],
                  ["特殊晋升", "不定期", "随时申请", "审批后次月"],
                  ["降级", "视情况", "考核 D 级触发", "次月"],
              ],
              col_widths=[4, 3, 4, 4])
    add_heading_cn(doc, "第十一条  晋升条件", 2)
    add_para(doc, "晋升须同时满足三项条件：① 现岗位任职满 12 个月；"
                  "② 近 2 次半年度考核等级均为 B+ 及以上，且至少 1 次 A 及以上；"
                  "③ 通过晋升评审委员会面试（含技术答辩 + 综合素质评估）。"
                  "破格晋升需 CTO 或 CEO 书面推荐。")

    # 第五章 离职
    add_heading_cn(doc, "第五章  离职管理", 1)
    add_heading_cn(doc, "第十二条  离职类型", 2)
    add_para(doc, "离职分为：① 协商解除（公司与员工协商一致）；"
                  "② 员工辞职（员工主动提出）；③ 公司辞退（员工违纪或不能胜任）；"
                  "④ 合同到期不续签。员工辞职须提前 30 天（试用期 3 天）提交书面申请，"
                  "经审批通过后方可办理离职手续。")
    add_heading_cn(doc, "第十三条  离职交接", 2)
    add_para(doc, "离职员工须完成以下交接：① 工作内容与进度文档移交接替人；"
                  "② 公司资产返还（电脑、工牌、文件、钥匙等）；③ 客户资源移交（销售岗位）；"
                  "④ 代码与文档归档（研发岗位）；⑤ 财务结算（借款、报销、未休年假折现）。"
                  "未完成交接的，公司有权暂缓出具离职证明。最后一日薪资与未休年假折现"
                  "在离职后 15 个工作日内打至员工工资卡。")

    add_heading_cn(doc, "附则", 1)
    add_para(doc, "本政策由人力资源部负责解释与修订，自 2024 年 1 月 10 日起施行，"
                  "原 2022 版同时废止。本政策与公司其他制度发生冲突时，以本政策为准。")

    out = DOCS_DIR / "HR政策2024版.docx"
    doc.save(out)
    print(f"[OK] {out.name}  ({out.stat().st_size // 1024} KB)")
    return out


# ═════════════════════════════════════════════
# 文档 3：行政通知-办公规范.docx
# ═════════════════════════════════════════════
def build_admin_notice(reimb_img):
    doc = Document()
    set_doc_default_font(doc)
    for s in doc.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Cm(2.5)

    add_cover(doc, "行政通知", "办公区域使用与管理规范",
              "2024-08", "2024-08-01", "ADM-NTC-2024-08")

    # 前言
    add_heading_cn(doc, "前言", 1)
    add_para(doc, "为规范办公区域使用秩序，提升行政服务效率，营造良好的工作环境，"
                  "特制定本规范。本规范适用于全体在职员工、外包人员、驻场客户及访客。"
                  "本规范由行政部负责解释与执行，自 2024 年 8 月 1 日起施行。"
                  "本规范所称办公区域包含：工位区、会议室、茶水间、休息区、停车场等公司所辖区域。")

    # 第一章 会议室
    add_heading_cn(doc, "第一章  会议室使用管理", 1)
    add_heading_cn(doc, "第一条  会议室分类", 2)
    add_table(doc,
              ["会议室编号", "容纳人数", "设备配置", "适用场景"],
              [
                  ["M-樱", "4 人", "电视、白板", "小型讨论、电话会议"],
                  ["M-梅", "6 人", "电视、白板、视频设备", "中型会议、客户接待"],
                  ["M-兰", "10 人", "投影、视频会议系统", "部门例会、培训"],
                  ["M-竹", "20 人", "全套音视频、同传", "全员大会、大型培训"],
                  ["M-菊", "40 人", "演讲台、专业灯光", "公司年会、对外活动"],
              ],
              col_widths=[3, 2.5, 5, 5])
    add_heading_cn(doc, "第二条  预约规则", 2)
    add_para(doc, "所有会议室须通过企业微信「会议室」模块预约，先约先得。"
                  "原则上同一团队每周预约 M-兰及以上会议室不超过 2 次，每次不超过 2 小时。"
                  "会议开始后 15 分钟未到的，系统自动释放会议室。"
                  "取消会议须提前 30 分钟操作，避免资源浪费。"
                  "外部客户来访需提前 1 个工作日通过行政部预约，并由前台引导接待。")
    add_heading_cn(doc, "第三条  使用规范", 2)
    add_para(doc, "会议期间应保持低音量，避免影响他人。会议结束后须：① 关闭空调、投影等电器；"
                  "② 擦拭白板；③ 椅子归位；④ 带走私人物品与垃圾；⑤ 关门。"
                  "M-兰、M-竹、M-菊 配备行政服务员，可在会议系统中勾选「茶水服务」「设备协助」等选项。")

    # 第二章 办公用品
    add_heading_cn(doc, "第二章  办公用品申领", 1)
    add_heading_cn(doc, "第四条  申领分类", 2)
    add_table(doc,
              ["类别", "示例", "申领方式", "额度"],
              [
                  ["常规文具", "笔、纸、文件夹、订书机", "自助领取区", "不限量"],
                  ["高价值文具", "计算器、剪刀、印泥", "OA 申领", "每季度 1 件"],
                  ["IT 耗材", "鼠标、键盘、U盘", "IT 工单", "损坏以旧换新"],
                  ["专业设备", "绘图板、激光笔", "部门审批", "按需申请"],
              ],
              col_widths=[3, 4.5, 3.5, 4.5])
    add_heading_cn(doc, "第五条  申领流程", 2)
    add_para(doc, "常规文具直接到茶水间旁「文具自助区」领取；高价值文具与 IT 耗材须通过"
                  "OA 系统提交申领单，由直属主管审批，行政部门 2 个工作日内配送至工位。"
                  "专业设备需部门负责人审批，行政与 IT 联合评估后采购。"
                  "员工离职时所有办公用品须如数归还，丢失的按采购价 80% 赔偿。")

    # 第三章 报销
    add_heading_cn(doc, "第三章  报销管理", 1)
    add_heading_cn(doc, "第六条  报销范围", 2)
    add_para(doc, "公司报销范围包括：差旅费（交通、住宿、出差补贴）、业务招待费、"
                  "办公用品采购、培训费、通讯费、其他经审批的业务支出。"
                  "报销须取得合规发票（增值税普通发票或专用发票），"
                  "发票抬头须为「智助科技有限公司」，税号 91110100MA01XXXXXX。"
                  "电子发票与纸质发票具有同等效力，但同一发票只能报销一次。")
    add_image(doc, reimb_img, caption="图3-1  费用报销审批流程图（按金额分级）")
    add_heading_cn(doc, "第七条  报销标准", 2)
    add_table(doc,
              ["费用类型", "P1-P2 标准", "P3-P4 标准", "P5/M 以上标准"],
              [
                  ["国内住宿（一线）", "600 元/晚", "800 元/晚", "1,200 元/晚"],
                  ["国内住宿（二三线）", "400 元/晚", "500 元/晚", "800 元/晚"],
                  ["国际住宿", "1,000 元/晚", "1,500 元/晚", "2,500 元/晚"],
                  ["出差餐补", "100 元/天", "150 元/天", "200 元/天"],
                  ["市内交通", "实报实销", "实报实销", "实报实销"],
                  ["业务招待", "150 元/人", "200 元/人", "300 元/人"],
              ],
              col_widths=[4, 4, 4, 4])
    add_heading_cn(doc, "第八条  报销时限", 2)
    add_para(doc, "员工应在费用发生后 30 个自然日内提交报销申请，超期需书面说明原因，"
                  "经部门负责人审批后方可报销。超过 90 天的报销原则上不予受理，"
                  "由员工自行承担。报销单据须按时间顺序整理，发票、审批单、明细清单齐全。"
                  "财务部在收到完整报销单后 7 个工作日内完成审核与打款。")

    # 第四章 差旅
    add_heading_cn(doc, "第四章  差旅管理", 1)
    add_heading_cn(doc, "第九条  出差审批", 2)
    add_para(doc, "出差须提前 3 个工作日通过 OA「出差申请」模块提交，"
                  "填写出差事由、目的地、时间、预算。审批权限：本城市 ≤ 2 天由主管审批；"
                  "3-5 天或跨省由部门负责人审批；5 天以上或出国由分管副总审批。"
                  "出差期间须每日在企业微信「外勤打卡」，作为出差真实性凭证。")
    add_heading_cn(doc, "第十条  交通工具标准", 2)
    add_table(doc,
              ["人员级别", "国内出行", "国际出行", "市内交通"],
              [
                  ["P1-P2", "高铁二等座 / 经济舱", "经济舱", "公交、地铁、出租车"],
                  ["P3-P4", "高铁一等座 / 经济舱", "经济舱", "出租车"],
                  ["P5/M1-M2", "高铁商务座 / 商务舱", "商务舱", "出租车、网约车"],
                  ["M3 以上", "高铁商务座 / 头等舱", "头等舱", "专车"],
              ],
              col_widths=[3.5, 4.5, 3.5, 4.5])
    add_heading_cn(doc, "第十一条  住宿预订", 2)
    add_para(doc, "公司协议酒店覆盖主要出差城市（北京、上海、深圳、成都、杭州、广州等），"
                  "员工须优先预订协议酒店，享受协议价并免去个人垫付。"
                  "协议酒店通过企业微信「商旅」模块直接预订，系统自动结算。"
                  "如无协议酒店或协议酒店已满，可通过携程商旅预订，超出标准的部分由个人承担。")

    # 第五章 安全
    add_heading_cn(doc, "第五章  办公区安全管理", 1)
    add_heading_cn(doc, "第十二条  门禁管理", 2)
    add_para(doc, "办公区实行 24 小时门禁管理，员工凭工牌刷卡进入。"
                  "工牌须妥善保管，不得转借他人。遗失工牌须 24 小时内报告行政部门，"
                  "补办费用 50 元。非工作时间（22:00 - 次日 07:00）进入办公区须在前台登记。"
                  "访客须由员工提前在企业微信预约，到前台凭身份证领取访客牌，由员工陪同进入。")
    add_heading_cn(doc, "第十三条  消防与应急", 2)
    add_para(doc, "员工应熟悉楼层消防通道位置与灭火器使用方法，"
                  "公司每半年组织一次消防演练。发现火灾隐患或火情须立即拨打 119 并通知行政部。"
                  "办公区内严禁吸烟（含电子烟），违规者每次罚款 500 元。"
                  "禁止使用大功率电器（电暖器、热得快等），避免电路过载。")

    add_heading_cn(doc, "附则", 1)
    add_para(doc, "本通知由行政部负责解释与修订。违反本规范的，"
                  "行政部有权视情节轻重给予警告、通报批评、罚款直至解除劳动合同等处理。"
                  "本通知自 2024 年 8 月 1 日起施行。")

    out = DOCS_DIR / "行政通知-办公规范.docx"
    doc.save(out)
    print(f"[OK] {out.name}  ({out.stat().st_size // 1024} KB)")
    return out


# ═════════════════════════════════════════════
# 文档 4：新员工入职指南.docx
# ═════════════════════════════════════════════
def build_onboarding_guide(timeline_img):
    doc = Document()
    set_doc_default_font(doc)
    for s in doc.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Cm(2.5)

    add_cover(doc, "新员工入职指南", "Newcomer Onboarding Guide",
              "V1.0", "2024-06-01", "HR-GDE-001")

    # 第一章 欢迎
    add_heading_cn(doc, "第一章  欢迎加入", 1)
    add_heading_cn(doc, "致新同事的一封信", 2)
    add_para(doc, "亲爱的同事：")
    add_para(doc, "欢迎你加入智助科技！在这里，我们相信每一位伙伴都是公司最珍贵的资产。"
                  "你的加入为我们注入了新的活力，我们也希望在未来的日子里为你提供施展才华的舞台、"
                  "成长的空间和值得珍藏的回忆。")
    add_para(doc, "本指南将帮助你快速融入公司，了解入职前后需要准备的事项、第一周的具体安排、"
                  "以及试用期内的成长路径。请仔细阅读，并按指引完成相关流程。"
                  "如在入职过程中有任何疑问，请随时联系你的 HRBP 或导师，我们将全程为你服务。")
    add_para(doc, "再次欢迎你，期待与你共同成长！")
    add_para(doc, "——人力资源部", align="right", indent_first=False)
    add_image(doc, timeline_img, caption="图2-1  新员工入职完整流程时间轴")

    # 第二章 入职前准备
    add_heading_cn(doc, "第二章  入职前准备", 1)
    add_heading_cn(doc, "第一条  需准备的材料清单", 2)
    add_para(doc, "请于入职日前一晚按清单整理好以下材料，并装入 A4 文件袋。"
                  "材料不全会影响劳动合同签订与社保公积金办理，请务必备齐。")
    add_table(doc,
              ["序号", "材料", "数量", "重要性", "备注"],
              [
                  ["1", "身份证（原件 + 复印件）", "复印件 2 份", "★★★", "正反面 A4 复印"],
                  ["2", "最高学历、学位证书", "原件 + 复印件 1 份", "★★★", "学信网可查"],
                  ["3", "上一家单位离职证明", "原件", "★★★", "加盖原单位公章"],
                  ["4", "体检报告（三甲医院）", "原件", "★★★", "近 3 个月内有效"],
                  ["5", "1 寸白底免冠照片", "纸质 4 张 + 电子版", "★★", "近期拍摄"],
                  ["6", "银行卡（工/建/招 行）", "复印件 1 份", "★★★", "本人开户"],
                  ["7", "户口本首页及本人页", "复印件 1 份", "★★", "办理社保用"],
                  ["8", "原单位社保、公积金账号", "记录", "★★", "办理转移用"],
              ],
              col_widths=[1.5, 5.5, 3, 2, 4.5])
    add_heading_cn(doc, "第二条  着装与物品", 2)
    add_para(doc, "入职当日请着商务休闲装（男士衬衫/Polo + 西裤/卡其裤；"
                  "女士衬衫/针织衫 + 西裤/半裙），避免拖鞋、短裤、背心。"
                  "建议自带水杯（公司提供饮用水但无一次性纸杯）。"
                  "办公电脑、工牌、文具等公司统一配发，无需自带。")

    # 第三章 第一天
    add_heading_cn(doc, "第三章  入职第一天", 1)
    add_heading_cn(doc, "第三条  时间表", 2)
    add_table(doc,
              ["时间", "事项", "地点", "负责人"],
              [
                  ["09:00 - 09:30", "前台签到、领取入职礼包", "一楼前台", "前台"],
                  ["09:30 - 10:30", "HR 报到、材料核验、签合同", "HR 会议室 A", "HRBP"],
                  ["10:30 - 11:30", "工位分配、IT 设备领取与开通", "工位区", "IT 工程师"],
                  ["11:30 - 12:00", "导师接洽、欢迎茶话会", "茶水间", "导师"],
                  ["12:00 - 13:30", "午餐（导师陪同）", "公司餐厅", "—"],
                  ["13:30 - 14:30", "公司介绍与组织架构", "M-兰 会议室", "HRBP"],
                  ["14:30 - 15:30", "公司制度与福利讲解", "M-兰 会议室", "HRBP"],
                  ["15:30 - 16:30", "OA 系统、企业微信、邮箱使用", "工位", "IT"],
                  ["16:30 - 17:30", "办公区参观、安全讲解", "全公司", "行政"],
                  ["17:30 - 18:00", "导师日终沟通、首周计划", "工位", "导师"],
              ],
              col_widths=[3.5, 6, 3.5, 3.5])
    add_heading_cn(doc, "第四条  入职礼包内容", 2)
    add_para(doc, "公司为新员工准备了一份入职礼包，包含：① 公司定制笔记本一本；"
                  "② 品牌签字笔一支；③ 公司文化 T 恤一件；④ 欢迎卡片（含 CEO 签名）；"
                  "⑤ 公司周边（贴纸、徽章）；⑥ HR 联系卡（含各部门联系人电话）。"
                  "礼包由 HR 在入职当日发放，如有缺漏请当场提出。")

    # 第四章 第一周
    add_heading_cn(doc, "第四章  第一周培训计划", 1)
    add_heading_cn(doc, "第五条  培训日程", 2)
    add_table(doc,
              ["天数", "上午（09:30-12:00）", "下午（14:00-17:30）"],
              [
                  ["Day 2", "公司文化与价值观", "产品体系介绍"],
                  ["Day 3", "技术栈与研发流程", "代码规范与版本控制"],
                  ["Day 4", "业务理解与客户画像", "案例分析 Workshop"],
                  ["Day 5", "安全与合规培训", "考试 + 答疑"],
              ],
              col_widths=[2.5, 7, 7])
    add_heading_cn(doc, "第六条  试用期内目标", 2)
    add_para(doc, "试用期内新员工需达成三项核心目标：① 完成全部入职培训并通过考试（满分 100，80 分及格）；"
                  "② 在导师指导下完成 1 个「入门级」项目任务，并在团队内做分享；"
                  "③ 与团队至少 5 名同事进行 1-on-1 沟通（由 HR 协助安排）。"
                  "导师会在第 30 天、第 60 天、第 90 天分别进行阶段性评估，"
                  "评估结果将作为转正决策的重要依据。")

    # 第五章 资源与帮助
    add_heading_cn(doc, "第五章  常用资源与求助渠道", 1)
    add_heading_cn(doc, "第七条  系统与平台", 2)
    add_table(doc,
              ["平台", "用途", "访问方式"],
              [
                  ["企业微信", "日常沟通、审批、打卡", "电脑 + 手机 App"],
                  ["OA 系统", "请假、报销、合同", "wx.zizhu.com"],
                  ["GitLab", "代码仓库、CI/CD", "git.zizhu.com"],
                  ["Confluence", "知识库、文档协作", "wiki.zizhu.com"],
                  ["Jira", "需求管理、缺陷追踪", "jira.zizhu.com"],
                  ["HR 服务台", "人事咨询、政策查询", "企业微信「HR 助手」"],
              ],
              col_widths=[3, 6, 6])
    add_heading_cn(doc, "第八条  常见问题求助", 2)
    add_para(doc, "Q: 忘记密码怎么办？ A: 联系 IT 工单系统或企业微信搜索「IT 服务台」。")
    add_para(doc, "Q: 如何申请年假？ A: 企业微信 OA → 请假 → 选择年假 → 主管审批。")
    add_para(doc, "Q: 工资条怎么看？ A: 每月 10 号登录 OA → 薪酬管理 → 工资单查询。")
    add_para(doc, "Q: 公司餐厅几点开饭？ A: 早 08:30-09:30，午 12:00-13:30，晚 18:00-19:00。")
    add_para(doc, "Q: 如何联系导师？ A: 导师信息会在入职首日由 HRBP 通过企业微信推送给你。")

    add_heading_cn(doc, "结语", 1)
    add_para(doc, "新环境、新同事、新挑战，难免有些紧张。请记住，公司每一位同事都曾是你，"
                  "勇敢开口求助是融入团队最快的方式。期待在智助科技与你携手共进！")

    out = DOCS_DIR / "新员工入职指南.docx"
    doc.save(out)
    print(f"[OK] {out.name}  ({out.stat().st_size // 1024} KB)")
    return out


# ─────────────────────────────────────────────
# main
# ─────────────────────────────────────────────
def main():
    print(f"[INFO] 输出目录：{DOCS_DIR}")
    print(f"[INFO] 中文字体：{CN_FONT}")
    print()

    print("[1/5] 生成图片资源 ...")
    org_img = gen_org_chart()
    salary_img = gen_salary_pie()
    reimb_img = gen_reimbursement_flow()
    onboarding_img = gen_onboarding_timeline()
    attend_img = gen_attendance_chart()
    print(f"  -> {len([org_img, salary_img, reimb_img, onboarding_img, attend_img])} 张图片")
    print()

    print("[2/5] 生成 员工手册V2.3.docx ...")
    build_employee_handbook(org_img, attend_img)

    print("[3/5] 生成 HR政策2024版.docx ...")
    build_hr_policy(salary_img)

    print("[4/5] 生成 行政通知-办公规范.docx ...")
    build_admin_notice(reimb_img)

    print("[5/5] 生成 新员工入职指南.docx ...")
    build_onboarding_guide(onboarding_img)

    print()
    print("=" * 60)
    print("文档生成完成，文件清单：")
    for f in sorted(DOCS_DIR.glob("*.docx")):
        print(f"  - {f.name}  ({f.stat().st_size // 1024} KB)")
    print()
    print("图片资源（在 docs/images/）：")
    for f in sorted(IMG_DIR.glob("*.png")):
        print(f"  - {f.name}")
    print("=" * 60)


if __name__ == "__main__":
    main()
