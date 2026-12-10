"""
可控含噪文档夹具（.docx 与 .pdf）生成器，用于实测 Dify 清洗与 Knowledge Pipeline 提取能力。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

DOCX_HEADER_NOISE = "NebulaOps Confidential - Page Header - Internal Draft"
DOCX_FOOTER_NOISE = "Internal Only - Do Not Distribute Outside Workspace"
PDF_HEADER_WATERMARK = "NEBULAOPS INTERNAL AUDIT DRAFT // DO NOT REDISTRIBUTE"
PDF_FOOTER_PREFIX = "Confidential - Page"


def _register_cjk_font() -> str:
    """注册 ReportLab 内置 CJK CID 字体以确保中文在跨平台环境正常嵌入与抽取。"""
    font_name = "STSong-Light"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont(font_name))
    return font_name


def generate_noisy_docx(output_path: Path) -> Path:
    """
    生成包含页眉页脚噪声、冗余空白行与结构化定价对比表的合成 .docx 文档。

    Args:
        output_path: 目标 .docx 文件输出路径

    Returns:
        已写入的 .docx 文件路径
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()

    # 1. 注入反复出现的页眉页脚文本噪声（检验清洗规则是否能剥离）
    section = doc.sections[0]
    section.header.paragraphs[0].text = DOCX_HEADER_NOISE
    section.footer.paragraphs[0].text = DOCX_FOOTER_NOISE

    doc.add_heading("星云智算（NebulaOps）企业私有化交付与报价补充附件", level=1)
    doc.add_paragraph("版本：2026 Q4 ｜ 校验标识：DOCX-NOISY-FIXTURE-01")

    # 2. 注入连续空行与伪分页噪声，模拟人工排版 Word 的脏格式
    for _ in range(4):
        doc.add_paragraph("")

    doc.add_heading("1. 订阅规格与并发基线表", level=2)
    doc.add_paragraph(
        "下表汇总了 Nebula-Lite、Nebula-Pro 与 Nebula-Enterprise-Max 在私有化边缘网关场景的并发基线与年付报价。"
    )

    rows = [
        ("版本名称", "并发上限 (QPS)", "SLA 承诺", "月度单价", "年度折后价"),
        ("Nebula-Lite", "200 QPS", "99.5%", "¥ 2,800", "¥ 28,560"),
        ("Nebula-Pro", "2,000 QPS", "99.9%", "¥ 12,000", "¥ 122,400"),
        ("Nebula-Enterprise-Max", "10,000 QPS", "99.95%", "¥ 48,000", "¥ 489,600"),
    ]
    table = doc.add_table(rows=len(rows), cols=len(rows[0]))
    table.style = "Table Grid"
    for r_idx, row_values in enumerate(rows):
        for c_idx, cell_text in enumerate(row_values):
            table.cell(r_idx, c_idx).text = cell_text

    for _ in range(3):
        doc.add_paragraph("   ")

    doc.add_heading("2. 弹性边缘网关扩容规则", level=2)
    doc.add_paragraph(
        "客户在 Nebula-Pro 基础上可将吞吐量从 2,000 QPS 弹性扩容至 5,000 QPS，"
        "对应弹性边缘网关包单价为 ¥ 6,500 / 月，且不享受年度包年叠加折扣。"
    )
    doc.add_paragraph(
        "若集群并发超过版本上限的 110% 且持续 30 秒，网关返回 HTTP 429 与 Retry-After 响应头。"
    )

    doc.save(str(output_path))
    return output_path


def generate_noisy_pdf(output_path: Path) -> Path:
    """
    生成多页、包含页眉水印、页脚页码噪声与跨页运维规范表的合成 .pdf 文档。

    Args:
        output_path: 目标 .pdf 文件输出路径

    Returns:
        已写入的 .pdf 文件路径
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    font_name = _register_cjk_font()

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "NebulaTitle",
        parent=styles["Heading1"],
        fontName=font_name,
        fontSize=15,
        leading=22,
    )
    body_style = ParagraphStyle(
        "NebulaBody",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=10.5,
        leading=16,
    )
    cell_style = ParagraphStyle(
        "NebulaCell",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=9,
        leading=13,
    )

    def _draw_header_footer(canvas_obj, doc_obj) -> None:
        canvas_obj.saveState()
        canvas_obj.setFont(font_name, 8)
        canvas_obj.setFillColor(colors.grey)
        canvas_obj.drawString(40, A4[1] - 28, PDF_HEADER_WATERMARK)
        canvas_obj.drawString(40, 24, f"{PDF_FOOTER_PREFIX} {doc_obj.page}")
        canvas_obj.restoreState()

    story = [
        Paragraph("星云智算（NebulaOps）生产运维应急与回滚合规手册（PDF 含噪样本）", title_style),
        Spacer(1, 10),
        Paragraph("校验标识：PDF-NOISY-FIXTURE-01 ｜ 现行版本：v3.2 ｜ 状态：active", body_style),
        Spacer(1, 12),
        Paragraph(
            "第一条 标准变更窗口限定为每周二、每周四凌晨 02:00 至 05:00（UTC+8）。"
            "法定节假日前 48 小时与季度大促期间进入全局封网状态，禁止执行 P0/P1 变更。",
            body_style,
        ),
        Spacer(1, 10),
        Paragraph(
            "第二条 在 15 分钟发布观察期内，如任意核心服务连续 3 分钟 HTTP 5xx 错误率大于 1.5%，"
            "或模型网关与 RAG 检索接口 P99 响应时间连续 3 分钟大于 800ms，必须立即执行 5 分钟内自动回滚。",
            body_style,
        ),
        Spacer(1, 14),
    ]

    table_data = [
        [
            Paragraph("变更等级", cell_style),
            Paragraph("覆盖场景", cell_style),
            Paragraph("审批与值守要求", cell_style),
        ],
        [
            Paragraph("P0 重大变更", cell_style),
            Paragraph("数据库主从切换、向量库全量重建", cell_style),
            Paragraph("SRE 总监与架构委员会双审批 + 双人实时值守", cell_style),
        ],
        [
            Paragraph("P1 常规发布", cell_style),
            Paragraph("微服务灰度、Knowledge Pipeline 管道变更", cell_style),
            Paragraph("研发负责人与 SRE 值班经理审批", cell_style),
        ],
    ]
    tbl = Table(table_data, colWidths=[90, 185, 220])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(tbl)

    # 3. 强制分页构造第二页，模拟跨页 PDF 抽取与噪声重复出现
    story.append(PageBreak())
    story.append(Paragraph("第三条 常见故障代码快速处置对照（第 2 页续）", title_style))
    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            "当遇到 ERR-5038 推理冷启动超时（504 Gateway Timeout）时，应启用 SSE 流式输出并将代理读取超时调整至 120s 以上；"
            "当遇到 ERR-6104 精确报错编号召回偏差时，应切换为混合检索模式（关键词权重 0.4）并启用 gte-rerank-v2 重排。",
            body_style,
        )
    )

    pdf_doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        topMargin=46,
        bottomMargin=44,
        leftMargin=40,
        rightMargin=40,
    )
    pdf_doc.build(story, onFirstPage=_draw_header_footer, onLaterPages=_draw_header_footer)
    return output_path


def generate_all_fixtures(generated_dir: Path) -> list[Path]:
    """
    批量生成 Stage 2 所需的全部可控含噪二进制夹具文件。

    Args:
        generated_dir: 生成文件输出目录

    Returns:
        已生成的二进制文件路径列表
    """
    docx_path = generate_noisy_docx(generated_dir / "nebula-pricing-noisy.docx")
    pdf_path = generate_noisy_pdf(generated_dir / "nebula-ops-noisy.pdf")
    return [docx_path, pdf_path]
