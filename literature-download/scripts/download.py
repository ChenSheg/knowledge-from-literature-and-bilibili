#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Open-access aware academic PDF downloader (stdlib only).

Two modes, controlled by flags:

1) Open-Access mode (DEFAULT) — downloads legally free full-text PDFs via a
   fallback chain of FREE sources:
       arXiv -> Unpaywall (DOI) -> Europe PMC OA -> PubMed Central (PMCID)
   Paywalled items are reported as skipped, never pirated.

2) Formal-journal mode (--formal) — fetches the publisher's PAYWALLED PDF by
   assuming you already have institutional access (e.g. ZJU aTrust VPN + CARSI
   SSO). It resolves the DOI to the publisher landing page, discovers the PDF
   link, and downloads it with your session cookie. Requires --cookies (or
   --cookie-file) exported from your browser after logging in via the
   institution. If the formal fetch fails (not authenticated), it falls back to
   the open-access chain automatically.

Usage:
  # --- open access (default) ---
  python download.py --id 2106.12345 --out ./pdfs
  python download.py --id 10.1002/ardp.70199 --email you@example.com --out ./pdfs
  python download.py --id PMC7239701 --out ./pdfs
  python download.py --pmid 42377770 --email you@example.com --out ./pdfs
  python download.py --csv ./lit_results.csv --email you@example.com --out ./pdfs

  # --- formal / paywalled journal (needs institutional access) ---
  python download.py --id 10.1038/s41586-026-10689-z --formal \
      --cookies "session=xxxx; token=yyyy" --out ./pdfs
  python download.py --id "https://www.nature.com/articles/s41586-026-10689-z" \
      --formal --cookie-file ./cookies.txt --out ./pdfs

Notes:
  * Unpaywall requires a contact email (--email), free & unlimited.
  * --cookies is a raw "name=value; name2=value2" string from your browser
    session. --cookie-file is a Netscape/Mozilla cookie jar (exported by
    browser extensions like "Get cookies.txt LOCALLY").
  * Only download PDFs you are entitled to access. Respect publisher terms.
"""
import argparse, csv, json, os, re, sys, time, urllib.request, urllib.parse

UA = "Mozilla/5.0 (literature-download skill)"

def _get(url, timeout=40, binary=False):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read() if binary else r.read().decode("utf-8", "replace")
    except Exception as e:
        print(f"[warn] GET failed {url[:80]} -> {e}", file=sys.stderr)
        return None

def safe_name(s, maxlen=80):
    s = re.sub(r"[^\w\-. ]+", "_", s or "paper").strip()
    return (s[:maxlen] or "paper").rstrip(". ")

def is_arxiv(idv):
    return bool(re.match(r"^\d{4}\.\d{4,5}(v\d+)?$", idv or "")) or (idv or "").lower().startswith("arxiv:")

def is_doi(idv):
    return (idv or "").lower().startswith("10.")

def is_pmcid(idv):
    return bool(re.match(r"^PMC\d+$", (idv or "").upper()))

def is_url(idv):
    return bool(idv and (idv.lower().startswith("http://") or idv.lower().startswith("https://")))

# ---------- binary download with optional cookies ----------
def _download_binary(url, dest, cookies=None, timeout=60):
    """GET a URL (binary), validate it is a real PDF, save to dest. Cookies
    enable authenticated (institutional) access. Returns True on success."""
    headers = {"User-Agent": UA, "Accept": "*/*"}
    if cookies:
        headers["Cookie"] = cookies
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
    except Exception as e:
        print(f"[warn] GET failed {url[:80]} -> {e}", file=sys.stderr)
        return False
    if not data or len(data) < 1000:
        return False
    if not data[:5].startswith(b"%PDF") and b"%PDF" not in data[:2048]:
        # Got HTML (login wall / landing) instead of a PDF.
        return False
    with open(dest, "wb") as f:
        f.write(data)
    return True

def download_pdf(url, dest):
    return _download_binary(url, dest, cookies=None)

# ---- resolvers (open access): return a candidate PDF url or None ----
def resolve_arxiv(idv):
    idv = idv.lower().replace("arxiv:", "")
    return f"https://arxiv.org/pdf/{idv}.pdf"

def resolve_unpaywall(doi, email):
    if not email:
        print("[info] skip Unpaywall (no --email)", file=sys.stderr)
        return None
    data = _get(f"https://api.unpaywall.org/v2/{urllib.parse.quote(doi)}?email={urllib.parse.quote(email)}")
    if not data:
        return None
    try:
        j = json.loads(data)
        loc = j.get("best_oa_location") or {}
        return loc.get("url_for_pdf") or None
    except Exception:
        return None

def resolve_europepmc(doi=None, pmid=None):
    q = f"DOI:{doi}" if doi else f"EXT_ID:{pmid} AND SRC:MED"
    data = _get("https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=" +
                urllib.parse.quote(q) + "&format=json&resultType=core&pageSize=1")
    if not data:
        return None
    try:
        res = json.loads(data).get("resultList", {}).get("result", [])
        if not res:
            return None
        r = res[0]
        pmcid = r.get("pmcid")
        for ft in (r.get("fullTextUrlList", {}) or {}).get("fullTextUrl", []):
            if ft.get("documentStyle") == "pdf" and ft.get("availability") in ("Open access", "Free"):
                return ft.get("url")
        if pmcid:
            return f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextPDF"
    except Exception:
        return None
    return None

def resolve_pmc(pmcid):
    pmcid = pmcid.upper()
    return f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmcid}/pdf/"

def pmid_to_doi(pmid):
    data = _get("https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=" +
                urllib.parse.quote(f"EXT_ID:{pmid}") + "&format=json&resultType=core&pageSize=1")
    if not data:
        return None
    try:
        res = json.loads(data).get("resultList", {}).get("result", [])
        return res[0].get("doi") if res else None
    except Exception:
        return None

# ---------- formal-journal mode (paywalled publisher PDF) ----------
def _get_follow(url, cookies=None, timeout=40):
    """GET HTML, follow redirects, return (html, final_url)."""
    headers = {"User-Agent": UA, "Accept": "text/html,*/*;q=0.8"}
    if cookies:
        headers["Cookie"] = cookies
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace"), r.geturl()
    except Exception as e:
        print(f"[warn] GET failed {url[:80]} -> {e}", file=sys.stderr)
        return None, url

def load_cookie_header(path):
    """Load a Netscape/Mozilla cookie jar and return a 'name=val; ...' header string."""
    try:
        import http.cookiejar as cj
        jar = cj.MozillaCookieJar(path)
        jar.load(ignore_discard=True, ignore_expires=True)
        return "; ".join(f"{c.name}={c.value}" for c in jar)
    except Exception as e:
        print(f"[warn] cookie file load failed: {e}", file=sys.stderr)
        return ""

def find_pdf_candidates(html, final_url, doi=""):
    """Heuristically discover candidate PDF URLs from a publisher landing page."""
    cands = []
    if html:
        # <meta name="citation_pdf_url" content="...">
        m = re.search(r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']([^"\']+)', html, re.I)
        if m:
            cands.append(m.group(1))
        # <link rel="alternate" type="application/pdf" href="...">
        m = re.search(r'<link[^>]+rel=["\']alternate["\'][^>]+type=["\']application/pdf["\'][^>]+href=["\']([^"\']+)', html, re.I)
        if m:
            cands.append(m.group(1))
        # any href ending in .pdf
        for m in re.finditer(r'href=["\']([^"\']+\.pdf)["\']', html, re.I):
            cands.append(m.group(1))
    # publisher-specific overrides (high-value, stable URL patterns)
    fu = final_url or ""
    host = urllib.parse.urlparse(fu).netloc.lower()
    if "nature.com" in host:
        m = re.search(r"/articles/([^/?#]+)", fu)
        if m:
            cands.append(f"https://www.nature.com/articles/{m.group(1)}.pdf")
    if "springer.com" in host and doi:
        cands.append(f"https://link.springer.com/content/pdf/{doi}.pdf")
    if "wiley.com" in host and doi:
        cands.append(f"https://onlinelibrary.wiley.com/doi/pdf/{doi}")
    if "acs.org" in host and doi:
        cands.append(f"https://pubs.acs.org/doi/pdf/{doi}")
    if "tandfonline.com" in host and doi:
        cands.append(f"https://www.tandfonline.com/doi/pdf/{doi}")
    # resolve relative URLs against the landing page
    out = []
    for c in cands:
        if c.startswith("//"):
            c = "https:" + c
        elif c.startswith("/"):
            c = urllib.parse.urljoin(fu, c)
        out.append(c)
    # de-duplicate, preserve order
    seen, res = set(), []
    for c in out:
        if c not in seen:
            seen.add(c)
            res.append(c)
    return res

def resolve_formal(idv, cookies, dest):
    """Try to download the paywalled publisher PDF to dest, assuming institutional
    access. idv may be a DOI or a publisher article URL. Returns True on success."""
    if idv and is_url(idv):
        landing, final = _get_follow(idv, cookies)
        doi = ""
    elif idv and is_doi(idv):
        landing, final = _get_follow(f"https://doi.org/{urllib.parse.quote(idv)}", cookies)
        doi = idv
    else:
        print("[formal] need a DOI or publisher article URL (got neither)", file=sys.stderr)
        return False
    cands = find_pdf_candidates(landing, final, doi)
    print(f"[formal] {len(cands)} candidate PDF URL(s) from {final}", file=sys.stderr)
    for url in cands:
        print(f"[formal] try: {url[:90]}", file=sys.stderr)
        if _download_binary(url, dest, cookies):
            return True
        time.sleep(0.5)
    print("[formal] could not retrieve PDF. Likely NOT authenticated: connect your "
          "institution VPN (e.g. ZJU aTrust) + log in via CARSI/ZJU SSO, then re-run "
          "with --cookies / --cookie-file.", file=sys.stderr)
    return False

# ---------- orchestration ----------
def resolve_and_download(idv=None, pmid=None, title=None, email=None, out=".",
                         formal=False, cookies=None):
    os.makedirs(out, exist_ok=True)
    label = idv or pmid or "paper"
    fname = safe_name(f"{label}_{title}" if title else label) + ".pdf"
    dest = os.path.join(out, fname)
    if os.path.exists(dest):
        print(f"[skip] already exists: {fname}")
        return True

    if formal:
        target = idv
        if (not target) and pmid:
            target = pmid_to_doi(pmid)
            if not target:
                print("[formal] could not resolve PMID -> DOI; skipping formal mode", file=sys.stderr)
        if target:
            print(f"[*] formal-journal mode: fetching publisher PDF for {target}", file=sys.stderr)
            if resolve_formal(target, cookies, dest):
                print(f"[ok] formal -> {fname}")
                return True
            print("[info] formal fetch failed; falling back to open-access chain...", file=sys.stderr)

    candidates = []
    if idv and is_arxiv(idv):
        candidates.append(("arxiv", resolve_arxiv(idv)))
    if idv and is_doi(idv):
        candidates.append(("unpaywall", resolve_unpaywall(idv, email)))
        candidates.append(("europepmc", resolve_europepmc(doi=idv)))
    if idv and is_pmcid(idv):
        candidates.append(("pmc", resolve_pmc(idv)))
    if pmid:
        candidates.append(("europepmc", resolve_europepmc(pmid=pmid)))

    for name, url in candidates:
        if not url:
            continue
        print(f"[try] {name}: {url[:90]}", file=sys.stderr)
        if download_pdf(url, dest):
            print(f"[ok] {name} -> {fname}")
            return True
        time.sleep(0.6)
    print(f"[fail] no free OA PDF found for {label} (may be paywalled)")
    return False

def main():
    ap = argparse.ArgumentParser(description="Academic PDF downloader (OA by default, --formal for paywalled).")
    ap.add_argument("--id", help="DOI / arXiv id / PMCID / publisher article URL")
    ap.add_argument("--pmid", help="PubMed ID")
    ap.add_argument("--csv", help="CSV from literature-search (doi,pmid,title columns)")
    ap.add_argument("--email", default="", help="contact email for Unpaywall (recommended)")
    ap.add_argument("--out", default="./pdfs")
    ap.add_argument("--formal", action="store_true",
                    help="fetch the PAYWALLED publisher PDF (needs institutional access + --cookies/--cookie-file)")
    ap.add_argument("--cookies", default="", help="raw cookie header string 'a=b; c=d' for authenticated access")
    ap.add_argument("--cookie-file", default="", help="Netscape/Mozilla cookie jar file for authenticated access")
    args = ap.parse_args()

    cookies = args.cookies or (load_cookie_header(args.cookie_file) if args.cookie_file else "")

    if args.csv:
        ok = fail = 0
        with open(args.csv, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                idv = (row.get("doi") or "").strip() or None
                pmid = (row.get("pmid") or "").strip() or None
                if not idv and not pmid:
                    continue
                if resolve_and_download(idv=idv, pmid=pmid, title=row.get("title"),
                                        email=args.email, out=args.out,
                                        formal=args.formal, cookies=cookies):
                    ok += 1
                else:
                    fail += 1
                time.sleep(1.0)
        print(f"\n[done] downloaded {ok}, failed/paywalled {fail} -> {args.out}")
    elif args.id or args.pmid:
        resolve_and_download(idv=args.id, pmid=args.pmid, email=args.email, out=args.out,
                             formal=args.formal, cookies=cookies)
    else:
        ap.error("provide --id, --pmid, or --csv")

if __name__ == "__main__":
    main()
