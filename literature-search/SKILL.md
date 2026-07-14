---
name: literature-search
description: |
  Multi-source academic literature search and collection. Search across PubMed, arXiv,
  Europe PMC, Crossref and Semantic Scholar in one command, de-duplicate
  by DOI/PMID/title, and export a clean CSV + JSON with title, authors, year, venue, DOI,
  PMID, URL and abstract. Zero API key required (stdlib only).
  Use when: collecting papers on a topic, building a literature corpus, running a
  systematic review scan, gathering PMIDs, or finding recent publications by keyword.
description_zh: "多源文献检索与收集（PubMed/arXiv/EuropePMC/Crossref/S2），一键去重导出 CSV/JSON"
description_en: "Multi-source literature search (PubMed/arXiv/EuropePMC/Crossref/S2) with dedup export"
version: 1.0.0
license: MIT
agent_created: true
metadata:
  category: research
  sources:
    - PubMed E-utilities
    - arXiv API
    - Europe PMC REST
    - Crossref API
    - Semantic Scholar Graph API
---

# Literature Search (文献收集)

一键跨多个学术数据源检索并汇总文献。纯 Python 标准库实现，**无需任何 API Key**，开箱即用。

## 支持数据源

| 源 | 覆盖 | 检索 | 摘要 | 备注 |
|----|------|:---:|:---:|------|
| `pubmed` | 生物医学 | ✅ | ✅ | 返回 PMID，适合医学/中药研究 |
| `arxiv` | 预印本(理工) | ✅ | ✅ | |
| `europepmc` | 生物医学+全文 | ✅ | ✅ | 含 OA 全文链接 |
| `crossref` | 全学科元数据 | ✅ | ⚠️ | DOI 权威，摘要不全 |
| `semanticscholar` | 综合 | ✅ | ✅ | 有速率限制 |

## 快速使用

```bash
# 基本检索（默认 pubmed,arxiv,europepmc,semanticscholar）
python scripts/search.py "traditional chinese medicine multidrug resistance" --limit 50

# 指定数据源 + 年份下限 + 输出路径
python scripts/search.py "berberine gastric cancer" \
    --sources pubmed,europepmc --limit 40 --year-from 2018 --out ./results/berberine
```

参数：
- `query`（必填）：检索关键词，支持布尔逻辑（如 `"cisplatin AND resistance"`）
- `--sources`：逗号分隔，可选 `pubmed,arxiv,europepmc,crossref,semanticscholar`
- `--limit`：每个源返回上限（默认 30）
- `--year-from`：只保留该年份及以后
- `--out`：输出文件前缀（生成 `<out>.csv` 和 `<out>.json`）

## 输出字段

`title, authors, year, venue, doi, pmid, url, abstract, source` — 已按 DOI/PMID/标题跨源去重，按年份倒序。CSV 使用 UTF-8-BOM，可直接用 Excel 打开。

## 典型工作流

1. 用本 skill 检索得到 CSV/JSON 文献清单；
2. 把 DOI/PMID/URL 交给 **literature-download** skill 批量下载 PDF；
3. 用 **literature-parse** skill 把 PDF 转成 Markdown/文本做后续分析。

## 提示

- PubMed 支持 MeSH 与字段限定语法，如 `"berberine"[Title] AND "2020"[PDAT]`。
- Semantic Scholar 免 key 时有速率限制，大批量检索建议错峰或减少并发源。
- 如需扩展 IEEE/ACM/Scopus 等付费源，可参考 `openags/paper-search-mcp` 项目。
