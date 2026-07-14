#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Multi-source academic literature search (zero-dependency, stdlib only).

Sources: PubMed (E-utilities), arXiv, Europe PMC, Crossref, Semantic Scholar.
No API key required. Outputs a de-duplicated CSV + JSON.

Usage:
  python search.py "query keywords" [--sources pubmed,arxiv,europepmc,crossref,semanticscholar]
                                     [--limit 30] [--out ./results] [--year-from 2020]

Examples:
  python search.py "traditional chinese medicine multidrug resistance" --limit 50
  python search.py "berberine gastric cancer" --sources pubmed,europepmc --year-from 2018
"""
import argparse, json, csv, sys, os, time, urllib.request, urllib.parse, xml.etree.ElementTree as ET

UA = "Mozilla/5.0 (literature-search skill)"

def _get(url, headers=None, retries=3, timeout=30):
    headers = headers or {}
    headers.setdefault("User-Agent", UA)
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    print(f"[warn] request failed: {url[:90]}... -> {last}", file=sys.stderr)
    return None

def norm(p):
    """Normalize a paper record."""
    return {
        "title": (p.get("title") or "").strip(),
        "authors": p.get("authors") or "",
        "year": str(p.get("year") or ""),
        "venue": p.get("venue") or "",
        "doi": (p.get("doi") or "").lower().strip(),
        "pmid": p.get("pmid") or "",
        "url": p.get("url") or "",
        "abstract": (p.get("abstract") or "").strip().replace("\n", " "),
        "source": p.get("source") or "",
    }

# ---------- PubMed ----------
def search_pubmed(q, limit, year_from):
    term = q
    if year_from:
        term += f' AND ("{year_from}"[Date - Publication] : "3000"[Date - Publication])'
    base = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
    es = _get(f"{base}/esearch.fcgi?db=pubmed&retmax={limit}&retmode=json&term=" + urllib.parse.quote(term))
    if not es:
        return []
    ids = json.loads(es).get("esearchresult", {}).get("idlist", [])
    if not ids:
        return []
    out = []
    ef = _get(f"{base}/efetch.fcgi?db=pubmed&retmode=xml&id=" + ",".join(ids))
    if not ef:
        return []
    try:
        root = ET.fromstring(ef)
    except Exception:
        return []
    for art in root.findall(".//PubmedArticle"):
        pmid = art.findtext(".//PMID") or ""
        title = art.findtext(".//ArticleTitle") or ""
        abst = " ".join(a.text or "" for a in art.findall(".//Abstract/AbstractText"))
        year = art.findtext(".//JournalIssue/PubDate/Year") or art.findtext(".//PubDate/MedlineDate") or ""
        venue = art.findtext(".//Journal/Title") or ""
        doi = ""
        for idn in art.findall(".//ArticleId"):
            if idn.get("IdType") == "doi":
                doi = idn.text or ""
        authors = "; ".join(
            f"{a.findtext('LastName') or ''} {a.findtext('ForeName') or ''}".strip()
            for a in art.findall(".//Author")[:8]
        )
        out.append(norm({"title": title, "authors": authors, "year": year[:4], "venue": venue,
                         "doi": doi, "pmid": pmid, "abstract": abst, "source": "pubmed",
                         "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"}))
    return out

# ---------- arXiv ----------
def search_arxiv(q, limit, year_from):
    url = "http://export.arxiv.org/api/query?search_query=all:" + urllib.parse.quote(q) + \
          f"&start=0&max_results={limit}&sortBy=relevance"
    data = _get(url)
    if not data:
        return []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    try:
        root = ET.fromstring(data)
    except Exception:
        return []
    for e in root.findall("a:entry", ns):
        title = (e.findtext("a:title", "", ns) or "").strip()
        summ = (e.findtext("a:summary", "", ns) or "").strip()
        pub = e.findtext("a:published", "", ns) or ""
        year = pub[:4]
        if year_from and year and year.isdigit() and int(year) < year_from:
            continue
        link = e.findtext("a:id", "", ns) or ""
        doi = e.findtext("a:doi", "", ns) or ""
        authors = "; ".join(a.findtext("a:name", "", ns) for a in e.findall("a:author", ns)[:8])
        out.append(norm({"title": title, "authors": authors, "year": year, "venue": "arXiv",
                         "doi": doi, "abstract": summ, "source": "arxiv", "url": link}))
    return out

# ---------- Europe PMC ----------
def search_europepmc(q, limit, year_from):
    query = q + (f" AND PUB_YEAR:[{year_from} TO 3000]" if year_from else "")
    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=" + urllib.parse.quote(query) + \
          f"&format=json&pageSize={limit}&resultType=core"
    data = _get(url)
    if not data:
        return []
    out = []
    for r in json.loads(data).get("resultList", {}).get("result", []):
        out.append(norm({"title": r.get("title"), "authors": r.get("authorString"),
                         "year": r.get("pubYear"), "venue": r.get("journalTitle"),
                         "doi": r.get("doi"), "pmid": r.get("pmid"),
                         "abstract": r.get("abstractText"), "source": "europepmc",
                         "url": f"https://europepmc.org/article/{r.get('source')}/{r.get('id')}" if r.get('id') else ""}))
    return out

# ---------- Crossref ----------
def search_crossref(q, limit, year_from):
    url = "https://api.crossref.org/works?query=" + urllib.parse.quote(q) + f"&rows={limit}"
    if year_from:
        url += f"&filter=from-pub-date:{year_from}-01-01"
    data = _get(url)
    if not data:
        return []
    out = []
    for it in json.loads(data).get("message", {}).get("items", []):
        title = (it.get("title") or [""])[0]
        year = ""
        try:
            year = str(it.get("published", {}).get("date-parts", [[None]])[0][0] or "")
        except Exception:
            pass
        authors = "; ".join(f"{a.get('family','')} {a.get('given','')}".strip() for a in it.get("author", [])[:8])
        out.append(norm({"title": title, "authors": authors, "year": year,
                         "venue": (it.get("container-title") or [""])[0], "doi": it.get("DOI"),
                         "abstract": it.get("abstract", ""), "source": "crossref", "url": it.get("URL")}))
    return out

# ---------- Semantic Scholar ----------
def search_semanticscholar(q, limit, year_from):
    fields = "title,abstract,year,venue,externalIds,authors,url"
    url = "https://api.semanticscholar.org/graph/v1/paper/search?query=" + urllib.parse.quote(q) + \
          f"&limit={min(limit,100)}&fields={fields}"
    if year_from:
        url += f"&year={year_from}-"
    data = _get(url)
    if not data:
        return []
    out = []
    for p in json.loads(data).get("data", []) or []:
        ext = p.get("externalIds") or {}
        out.append(norm({"title": p.get("title"),
                         "authors": "; ".join(a.get("name","") for a in (p.get("authors") or [])[:8]),
                         "year": p.get("year"), "venue": p.get("venue"),
                         "doi": ext.get("DOI"), "pmid": ext.get("PubMed"),
                         "abstract": p.get("abstract"), "source": "semanticscholar", "url": p.get("url")}))
    return out

SOURCES = {
    "pubmed": search_pubmed, "arxiv": search_arxiv, "europepmc": search_europepmc,
    "crossref": search_crossref, "semanticscholar": search_semanticscholar,
}

def dedup(papers):
    seen, out = {}, []
    for p in papers:
        key = p["doi"] or p["pmid"] or p["title"].lower()[:80]
        if not key:
            continue
        if key in seen:
            # merge: prefer record with abstract
            if not seen[key]["abstract"] and p["abstract"]:
                seen[key]["abstract"] = p["abstract"]
            continue
        seen[key] = p
        out.append(p)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--sources", default="pubmed,arxiv,europepmc,semanticscholar")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--year-from", type=int, default=0)
    ap.add_argument("--out", default="./lit_results")
    args = ap.parse_args()

    srcs = [s.strip() for s in args.sources.split(",") if s.strip() in SOURCES]
    all_papers = []
    for s in srcs:
        print(f"[*] searching {s} ...", file=sys.stderr)
        try:
            res = SOURCES[s](args.query, args.limit, args.year_from or None)
            print(f"    -> {len(res)} results", file=sys.stderr)
            all_papers.extend(res)
        except Exception as e:
            print(f"    !! {s} error: {e}", file=sys.stderr)
        time.sleep(0.5)

    papers = dedup(all_papers)
    papers.sort(key=lambda p: p["year"], reverse=True)

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True) if os.path.dirname(args.out) else None
    base = args.out
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(papers, f, ensure_ascii=False, indent=2)
    with open(base + ".csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(papers[0].keys()) if papers else
                           ["title","authors","year","venue","doi","pmid","url","abstract","source"])
        w.writeheader()
        w.writerows(papers)
    print(f"\n[done] {len(papers)} unique papers -> {base}.csv / {base}.json")

if __name__ == "__main__":
    main()
