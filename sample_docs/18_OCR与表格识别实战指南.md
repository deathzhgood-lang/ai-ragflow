---
title: OCR 与表格结构识别实战指南
kb_id: ai-runbook-ocr-table
version: 2026.08
updated: 2026-08-04
domain: AI应用开发/文档智能
tags: [OCR, Tesseract, PaddleOCR, PP-StructureV3, PyMuPDF, 表格识别, 阅读顺序]
aliases: [OCR如何配置, 扫描PDF怎么识别, 表格如何解析, 双栏PDF读取, 文档OCR调优]
status: verified
---

# OCR 与表格结构识别实战指南

> 检索摘要：覆盖原生文本优先、OCR 回退、图像预处理、版面/表格结构、质量评测与 RAG 入库。

## 本文索引

1. 快速执行清单
2. 文档路由
3. PDF 文本与阅读顺序
4. OCR 预处理
5. 表格和复杂版面
6. RAG 切块与引用
7. 评测与故障排查
8. 权威来源

## 快速执行清单

1. 逐页检测是否存在可用文本层；原生文本优先，只有空白、乱码或覆盖率低的页面才进入 OCR。
2. PDF 保存 page、block 坐标和阅读顺序；双栏按列和纵坐标恢复，不直接使用文件内部字符串顺序。
3. OCR 前记录原图，按样本实验 200–300 DPI、旋转/纠偏、裁边、去噪、二值化和对比度；不要一次叠加全部预处理。
4. 普通文本使用 OCR，复杂页面使用版面分析；表格保存单元格、行列关系、表头和 HTML/Markdown，不压成无结构文本。
5. 为每个块保存页码、区域、置信度、引擎/模型版本；低置信内容进入人工复核或降低检索权重。
6. 用 CER/WER、字段准确率、表格单元格/结构准确率和人工抽检验收；扫描、双栏、表格、印章、倾斜和低清晰度分组报告。

## 2. 文档路由

```text
上传 → 文件类型检查 → 逐页文本层评估
  ├─ 文本可用 → 块/词坐标提取 → 阅读顺序恢复
  └─ 文本不可用 → 页面渲染 → 预处理 → OCR/版面分析
表格区域 → 表格结构识别
统一输出 → Markdown/结构化 JSON → 语义切块 → RAG
```

“有文本”不等于“文本可用”。评估字符数、可打印字符比例、重复字符、文字覆盖区域和抽样阅读质量。混合 PDF 允许部分页面原生解析、部分页面 OCR。

## 3. PDF 文本与阅读顺序

PyMuPDF 的普通 `get_text()` 可能不按自然阅读顺序返回 PDF 内容。使用 blocks 或 words 获取坐标，根据版面恢复顺序：

```python
import pymupdf

with pymupdf.open("input.pdf") as doc:
    for page_no, page in enumerate(doc):
        blocks = page.get_text("blocks", sort=True)
        for x0, y0, x1, y1, text, *_ in blocks:
            print(page_no + 1, x0, y0, text)
```

`sort=True` 不是所有复杂版面的最终答案。双栏、侧栏、脚注和跨页表格仍需版面规则或模型。页眉页脚应识别并标记，不能简单删除可能包含条款编号的内容。

## 4. OCR 预处理

Tesseract 官方建议从缩放、二值化、去噪、膨胀/腐蚀、纠偏、边框和 Page Segmentation Mode 等方向排查。预处理必须可配置并保存中间图，便于比较。对票据、代码或数字列，可使用词典、模式或字符白名单，但白名单错误会直接删除合法字符。

OCR 输出保存文本、框、置信度、语言、DPI、预处理参数和引擎版本。置信度不是绝对正确率，需要用业务样本校准。

## 5. 表格和复杂版面

PaddleOCR PP-StructureV3 包含版面检测、OCR、可选文档预处理、表格识别、公式、印章和图表等模块，并可输出 JSON、可视化结果与 Markdown。表格结果可包含单元格框、识别文字和 HTML。

表格 RAG 推荐双表示：

```text
结构表示：HTML/JSON，保留 rowspan/colspan、表头和单元格坐标
检索表示：表名 + 表头路径 + 行键 + 单元格内容
```

每个切块包含表名和表头，跨页表格保留 continuation 标记。金额、日期和百分比需要类型校验；不要让语言模型凭视觉顺序猜列关系。

## 6. RAG 切块与引用

普通段落按标题切块；表格按表或若干行切块；公式、图题和正文保持关联。引用保存页面和区域，前端可定位原文。OCR 文本应保留原始结果与清洗结果，语言模型纠错只能作为派生版本，不能覆盖证据原文。

将 OCR 置信度、解析方式和质量告警放入元数据。查询数值时优先使用结构化表格结果；总结性问题再使用 Markdown 表示。

## 7. 评测与故障排查

- 文字正确但顺序错：版面恢复问题，不是 OCR 字符识别问题。
- 表格数字正确但回答错列：结构/表头丢失，不能只存行文本。
- 扫描页完全为空：页面未渲染、语言包缺失或阈值误判没有触发 OCR。
- 低清晰度越处理越差：预处理组合不适合样本，回到原图做单变量实验。
- PDF 处理很慢：只对需要的页 OCR，限制 DPI/页数，并使用后台任务与进度。

建立黄金文档集，包含清晰文本 PDF、扫描 PDF、双栏论文、复杂表格、旋转页面、低清图和中英混排。逐类统计字符错误率、字段/表格正确率、每页耗时、失败率和人工复核量。

## 8. 权威来源

- PP-StructureV3：https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html
- PaddleOCR Installation：https://www.paddleocr.ai/main/en/version3.x/installation.html
- PyMuPDF Text Recipes：https://pymupdf.readthedocs.io/en/latest/recipes-text.html
- Tesseract Improve Quality：https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html

