#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Academic PDF content parser -> Markdown / plain text / structured JSON.

Backends (auto-selected, best available first):
  1. pymupdf4llm  -> layout-aware Markdown (best for native PDFs)  [pip install pymupdf4llm]
  2. PyMuPDF/fitz -> plain text + heuristic Markdown headings       [usually preinstalled]
For scanned PDFs / complex formulas & tables, use MinerU instead (see SKILL.md).

Usage:
  python parse.py paper.pdf                      # -> paper.md (+ paper.meta.json)
  python parse.py paper.pdf --format txt         # plain text
  python parse.py ./pdfs --out ./parsed          # batch a directory
  python parse.py paper.pdf --backend fitz       # force a backend

Outputs per PDF: <name>.md or <name>.txt, plus <name>.meta.json (title, author, pages,
extracted abstract, section list).
"""
import argparse, json, os, re, sys, glob

def try_pymupdf4llm(path):
    try:
        import pymupdf4llm
        return pymupdf4llm.to_markdown(path)
    except ImportError:
        return None
    except Exception as e:
        print(f"[warn] pymupdf4llm failed: {e}", file=sys.stderr)
        return None

def fitz_extract(path):
    import fitz  # PyMuPDF
    doc = fitz.open(path)
    meta = dict(doc.metadata or {})
    pages_text = []
    for page in doc:
        pages_text.append(page.get_text("text"))
    full = "\n".join(pages_text)
    info = {"title": meta.get("title", ""), "author": meta.get("author", ""),
            "pages": doc.page_count}
    doc.close()
    return full, info

def heuristic_markdown(text):
    """Turn plain text into rough Markdown: detect ALL-CAPS / numbered section headers."""
    lines = text.split("\n")
    out = []
    heading_re = re.compile(r"^\s*(\d{1,2}(\.\d{1,2})*)\s+[A-Z].{2,60}$")
    common = re.compile(r"^\s*(abstract|introduction|methods?|materials and methods|results?|"
                        r"discussion|conclusions?|references|acknowledg(e)?ments?)\s*$", re.I)
    for ln in lines:
        s = ln.strip()
        if not s:
            out.append("")
            continue
        if common.match(s) or heading_re.match(s) or (s.isupper() and 3 <= len(s) <= 60):
            out.append(f"\n## {s.title() if s.isupper() else s}\n")
        else:
            out.append(s)
    md = "\n".join(out)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md

def extract_abstract(text):
    m = re.search(r"(?is)\babstract\b[:.\s]*(.{100,2500}?)(?:\n\s*\n|\b(introduction|keywords|1\.\s))", text)
    return (m.group(1).strip().replace("\n", " ") if m else "")[:2000]

def list_sections(md):
    return [h.strip("# ").strip() for h in re.findall(r"(?m)^#{1,3}\s+(.+)$", md)][:40]

def parse_one(path, fmt, backend, out_dir):
    name = os.path.splitext(os.path.basename(path))[0]
    os.makedirs(out_dir, exist_ok=True)

    md = None
    used = ""
    if backend in ("auto", "pymupdf4llm"):
        md = try_pymupdf4llm(path)
        if md:
            used = "pymupdf4llm"
    plain, info = ("", {})
    if md is None:
        try:
            plain, info = fitz_extract(path)
            used = "fitz"
            md = heuristic_markdown(plain) if fmt == "md" else plain
        except Exception as e:
            print(f"[fail] {path}: {e}", file=sys.stderr)
            return False
    else:
        # still get metadata via fitz for the meta file
        try:
            plain, info = fitz_extract(path)
        except Exception:
            plain, info = md, {}

    ext = "md" if fmt == "md" else "txt"
    content = md if fmt == "md" else (plain or md)
    out_path = os.path.join(out_dir, f"{name}.{ext}")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(content)

    meta = {
        "source_pdf": os.path.abspath(path),
        "backend": used,
        "title": info.get("title", "") or name,
        "author": info.get("author", ""),
        "pages": info.get("pages", 0),
        "abstract": extract_abstract(plain or md),
        "sections": list_sections(md if fmt == "md" else heuristic_markdown(plain or "")),
        "chars": len(content),
    }
    with open(os.path.join(out_dir, f"{name}.meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f"[ok] {os.path.basename(path)} ({used}, {meta['pages']}p, {meta['chars']} chars) -> {out_path}")
    return True

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", help="a PDF file or a directory of PDFs")
    ap.add_argument("--format", choices=["md", "txt"], default="md")
    ap.add_argument("--backend", choices=["auto", "pymupdf4llm", "fitz"], default="auto")
    ap.add_argument("--out", default=None, help="output dir (default: alongside input)")
    args = ap.parse_args()

    if os.path.isdir(args.input):
        pdfs = sorted(glob.glob(os.path.join(args.input, "*.pdf")))
        out_dir = args.out or os.path.join(args.input, "parsed")
    else:
        pdfs = [args.input]
        out_dir = args.out or os.path.dirname(os.path.abspath(args.input)) or "."

    if not pdfs:
        print("[error] no PDF found", file=sys.stderr)
        sys.exit(1)

    ok = 0
    for p in pdfs:
        if parse_one(p, args.format, args.backend, out_dir):
            ok += 1
    print(f"\n[done] parsed {ok}/{len(pdfs)} -> {out_dir}")

if __name__ == "__main__":
    main()
