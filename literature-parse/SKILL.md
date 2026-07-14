---
name: literature-parse
description: |
  Parse academic PDF content into Markdown, plain text, or structured JSON. Auto-selects
  the best available backend: pymupdf4llm for layout-aware Markdown, falling back to
  PyMuPDF/fitz with heuristic heading detection. Extracts title, author, page count,
  abstract and section list. Supports single files and batch directory processing. For
  scanned PDFs or heavy formulas/tables, guides you to MinerU (SOTA open-source parser).
  Use when: converting papers to Markdown/text, extracting abstracts or sections,
  preparing PDFs for RAG/LLM analysis, or building a parsed literature corpus.
description_zh: "学术 PDF 解析为 Markdown/文本/JSON（pymupdf4llm/PyMuPDF），提取摘要与章节，支持批量"
description_en: "Parse PDFs to Markdown/text/JSON with metadata, abstract & section extraction"
version: 1.0.0
license: MIT
agent_created: true
metadata:
  category: research
  sources:
    - pymupdf4llm
    - PyMuPDF (fitz)
    - MinerU (opendatalab)
---

# Literature Parse (文献内容解析)

把 PDF 论文解析成 Markdown / 纯文本 / 结构化 JSON，自动提取标题、作者、页数、摘要与章节列表。

## 后端策略（自动择优）

| 优先级 | 后端 | 适用 | 安装 |
|:---:|------|------|------|
| 1 | `pymupdf4llm` | 版式感知 Markdown，原生 PDF 最佳 | `pip install pymupdf4llm` |
| 2 | `PyMuPDF/fitz` | 纯文本 + 启发式标题识别，通常已预装 | `pip install pymupdf` |
| — | **MinerU** | 扫描件 / 复杂公式表格（SOTA，需 GPU 更佳） | 见下方 |

脚本会自动检测：装了 `pymupdf4llm` 就用它出 Markdown，否则回退 `fitz`。

## 快速使用

```bash
# 单篇 -> paper.md + paper.meta.json
python scripts/parse.py paper.pdf

# 纯文本输出
python scripts/parse.py paper.pdf --format txt

# 批量解析一个目录（输出到 <dir>/parsed）
python scripts/parse.py ./pdfs --out ./parsed

# 强制指定后端
python scripts/parse.py paper.pdf --backend fitz
```

参数：
- `input`：单个 PDF 或包含 PDF 的目录
- `--format`：`md`（默认，Markdown）或 `txt`（纯文本）
- `--backend`：`auto`（默认）/ `pymupdf4llm` / `fitz`
- `--out`：输出目录

## 输出

每篇 PDF 生成：
- `<name>.md` 或 `<name>.txt` — 正文
- `<name>.meta.json` — 标题、作者、页数、**摘要**、章节列表、字符数、所用后端

## 高精度场景：MinerU

原生 PDF 用本 skill 足够；若遇到**扫描件、复杂公式、跨栏/合并单元格表格**，推荐用 MinerU（OmniDocBench 综合第一）：

```bash
pip install -U "mineru[core]"
mineru -p paper.pdf -o ./out          # 输出 markdown + 图片 + 结构化 json
```

- 项目：https://github.com/opendatalab/MinerU
- 特点：84 种语言 OCR、UniMERNet 公式识别、自动过滤页眉页脚、可 GPU 加速。

## 与其他 skill 衔接

上游 **literature-download** 下载 PDF → 本 skill 解析 → Markdown/JSON 供后续 RAG、综述、知识图谱抽取使用。
