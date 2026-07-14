#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bilibili video -> text/subtitle extractor.

Three paths auto-chain (first hit wins):
  1. Official/AI CC subtitles via Bilibili's WBI-signed player API (zero deps, stdlib only).
  2. Official AI transcript via x/web-interface/view/conclusion/get (needs SESSDATA cookie;
     returns the full speech-to-text with timestamps, NO model download required).
  3. Fallback: download audio with yt-dlp and transcribe with faster-whisper.

Usage:
  python bili_transcript.py BV1oPFDzQEG7 --out ./bili
  python bili_transcript.py "https://www.bilibili.com/video/BV1oPFDzQEG7" --out ./bili
  python bili_transcript.py BV1... --sessdata "<your SESSDATA cookie>"   # unlock AI transcript
  python bili_transcript.py BV1... --whisper-model medium                # force whisper fallback settings

Output: <BV>_<title>.txt (plain text) and <BV>_<title>.srt (timed) in --out.
"""
import argparse, hashlib, json, os, re, sys, time, urllib.request, urllib.parse, subprocess, shutil

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
REFERER = "https://www.bilibili.com/"

MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]

def _req(url, cookie=""):
    headers = {"User-Agent": UA, "Referer": REFERER}
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")

def parse_bv(s):
    m = re.search(r"(BV[0-9A-Za-z]{10})", s or "")
    return m.group(1) if m else None

# ---------- WBI signing ----------
def get_wbi_keys(cookie=""):
    data = json.loads(_req("https://api.bilibili.com/x/web-interface/nav", cookie))
    wbi = data.get("data", {}).get("wbi_img", {})
    img = wbi.get("img_url", ""); sub = wbi.get("sub_url", "")
    img_key = img.rsplit("/", 1)[-1].split(".")[0]
    sub_key = sub.rsplit("/", 1)[-1].split(".")[0]
    return img_key, sub_key

def get_mixin_key(img_key, sub_key):
    orig = img_key + sub_key
    return "".join(orig[i] for i in MIXIN_KEY_ENC_TAB)[:32]

def wbi_sign(params, cookie=""):
    img_key, sub_key = get_wbi_keys(cookie)
    mixin = get_mixin_key(img_key, sub_key)
    params = dict(params)
    params["wts"] = int(time.time())
    items = sorted(params.items())
    # remove special chars from values
    query = urllib.parse.urlencode(
        [(k, re.sub(r"[!'()*]", "", str(v))) for k, v in items])
    params["w_rid"] = hashlib.md5((query + mixin).encode()).hexdigest()
    return urllib.parse.urlencode(sorted(params.items()))

# ---------- subtitle fetch ----------
def get_video_info(bv, cookie=""):
    data = json.loads(_req(f"https://api.bilibili.com/x/web-interface/view?bvid={bv}", cookie))
    d = data.get("data", {})
    return d.get("title", bv), d.get("cid"), d.get("aid"), d.get("owner", {}).get("mid")

def get_subtitles(bv, cid, cookie=""):
    q = wbi_sign({"bvid": bv, "cid": cid}, cookie)
    data = json.loads(_req(f"https://api.bilibili.com/x/player/wbi/v2?{q}", cookie))
    subs = data.get("data", {}).get("subtitle", {}).get("subtitles", []) or []
    return subs

def fetch_json3(url):
    if url.startswith("//"):
        url = "https:" + url
    return json.loads(_req(url))

# ---------- official AI subtitle (conclusion/get) ----------
def get_conclusion_subtitles(bv, cid, up_mid, cookie=""):
    """Bilibili's official AI-generated transcript (x/web-interface/view/conclusion/get).
    Returns (txt, srt) or (None, None) if unavailable. Requires SESSDATA cookie."""
    if not cookie:
        return None, None
    params = {"bvid": bv, "cid": cid, "up_mid": up_mid}
    q = wbi_sign(params, cookie)
    url = f"https://api.bilibili.com/x/web-interface/view/conclusion/get?{q}"
    data = json.loads(_req(url, cookie))
    if data.get("code") != 0:
        return None, None
    mr = data.get("data", {}).get("model_result", {})
    parts = mr.get("subtitle", []) or []
    if not parts:
        return None, None
    body = []
    for p in parts:
        for seg in (p.get("part_subtitle", []) or []):
            body.append({
                "from": float(seg.get("start_timestamp") or 0),
                "to": float(seg.get("end_timestamp") or 0),
                "content": seg.get("content", ""),
            })
    body = [b for b in body if b["content"]]
    if not body:
        return None, None
    def ts(t):
        h = int(t // 3600); m = int((t % 3600) // 60); s = int(t % 60); ms = int((t - int(t)) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    txt = [b["content"] for b in body]
    srt = [f"{i}\n{ts(b['from'])} --> {ts(b['to'])}\n{b['content']}\n" for i, b in enumerate(body, 1)]
    return "\n".join(txt), "\n".join(srt)

def json3_to_text_srt(j):
    body = j.get("body", [])
    lines_txt = [seg.get("content", "").strip() for seg in body if seg.get("content")]
    def ts(t):
        h = int(t // 3600); m = int((t % 3600) // 60); s = int(t % 60); ms = int((t - int(t)) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    srt = []
    for i, seg in enumerate(body, 1):
        srt.append(f"{i}\n{ts(seg.get('from',0))} --> {ts(seg.get('to',0))}\n{seg.get('content','').strip()}\n")
    return "\n".join(lines_txt), "\n".join(srt)

def safe(s, n=60):
    return re.sub(r"[^\w\-. ]+", "_", s or "video").strip()[:n] or "video"

# ---------- whisper fallback ----------
def whisper_fallback(bv, title, out_dir, model="medium"):
    ytdlp = shutil.which("yt-dlp")
    if not ytdlp:
        print("[fallback] yt-dlp not installed. Install:  pip install yt-dlp faster-whisper", file=sys.stderr)
        print("           (audio is decoded via PyAV, so ffmpeg.exe is NOT required)", file=sys.stderr)
        return False
    try:
        import faster_whisper  # noqa
    except ImportError:
        print("[fallback] faster-whisper not installed. Install:  pip install faster-whisper", file=sys.stderr)
        return False

    audio = os.path.join(out_dir, f"{safe(bv)}.m4a")
    print("[fallback] downloading audio via yt-dlp ...", file=sys.stderr)
    subprocess.run([ytdlp, "-f", "bestaudio[ext=m4a]/bestaudio", "-o", audio,
                    f"https://www.bilibili.com/video/{bv}"], check=False)
    if not os.path.exists(audio):
        print("[fallback] audio download failed", file=sys.stderr)
        return False
    print(f"[fallback] transcribing with faster-whisper ({model}) ... (first run downloads model)", file=sys.stderr)
    from faster_whisper import WhisperModel
    m = WhisperModel(model, device="auto", compute_type="int8")
    segments, info = m.transcribe(audio, language=None, vad_filter=True)
    txt, srt = [], []
    def ts(t):
        h=int(t//3600); mi=int((t%3600)//60); s=int(t%60); ms=int((t-int(t))*1000)
        return f"{h:02d}:{mi:02d}:{s:02d},{ms:03d}"
    for i, seg in enumerate(segments, 1):
        txt.append(seg.text.strip())
        srt.append(f"{i}\n{ts(seg.start)} --> {ts(seg.end)}\n{seg.text.strip()}\n")
    base = os.path.join(out_dir, f"{safe(bv)}_{safe(title)}")
    open(base + ".txt", "w", encoding="utf-8").write("\n".join(txt))
    open(base + ".srt", "w", encoding="utf-8").write("\n".join(srt))
    try: os.remove(audio)
    except OSError: pass
    print(f"[ok] whisper transcript -> {base}.txt / .srt")
    return True

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", help="BV id or bilibili video URL")
    ap.add_argument("--out", default="./bili")
    ap.add_argument("--sessdata", default="", help="SESSDATA cookie value (unlocks more subtitles)")
    ap.add_argument("--whisper-model", default="medium", help="faster-whisper model for fallback")
    ap.add_argument("--no-fallback", action="store_true", help="do not use whisper if no CC subtitle")
    args = ap.parse_args()

    bv = parse_bv(args.video)
    if not bv:
        print("[error] could not find a BV id in input", file=sys.stderr); sys.exit(1)
    os.makedirs(args.out, exist_ok=True)
    cookie = f"SESSDATA={args.sessdata}" if args.sessdata else ""

    try:
        title, cid, aid, up_mid = get_video_info(bv, cookie)
    except Exception as e:
        print(f"[error] cannot get video info: {e}", file=sys.stderr); sys.exit(1)
    print(f"[*] {bv}  cid={cid}  aid={aid}  up_mid={up_mid}  title={title}", file=sys.stderr)

    subs = []
    try:
        subs = get_subtitles(bv, cid, cookie)
    except Exception as e:
        print(f"[warn] subtitle api failed: {e}", file=sys.stderr)

    if subs:
        sub = subs[0]  # prefer first (often the AI/zh one)
        print(f"[*] found {len(subs)} subtitle track(s), using lan={sub.get('lan')}", file=sys.stderr)
        try:
            j = fetch_json3(sub["subtitle_url"])
            txt, srt = json3_to_text_srt(j)
            base = os.path.join(args.out, f"{bv}_{safe(title)}")
            open(base + ".txt", "w", encoding="utf-8").write(txt)
            open(base + ".srt", "w", encoding="utf-8").write(srt)
            print(f"[ok] CC subtitle -> {base}.txt / .srt  ({len(txt)} chars)")
            return
        except Exception as e:
            print(f"[warn] failed to parse subtitle: {e}", file=sys.stderr)

    # Path 2: official AI transcript (conclusion/get) — needs SESSDATA
    if cookie:
        try:
            print("[*] no CC subtitle; trying official AI transcript (conclusion/get)...", file=sys.stderr)
            txt, srt = get_conclusion_subtitles(bv, cid, up_mid, cookie)
            if txt:
                base = os.path.join(args.out, f"{bv}_{safe(title)}")
                open(base + ".txt", "w", encoding="utf-8").write(txt)
                open(base + ".srt", "w", encoding="utf-8").write(srt)
                print(f"[ok] AI transcript (conclusion/get) -> {base}.txt / .srt  ({len(txt)} chars)")
                return
            else:
                print("[info] conclusion/get returned no subtitle (unsupported / no speech).", file=sys.stderr)
        except Exception as e:
            print(f"[warn] conclusion/get failed: {e}", file=sys.stderr)

    print("[info] no usable CC/AI subtitle (try --sessdata for logged-in AI transcript).", file=sys.stderr)
    if args.no_fallback:
        sys.exit(2)
    whisper_fallback(bv, title, args.out, args.whisper_model)

if __name__ == "__main__":
    main()
