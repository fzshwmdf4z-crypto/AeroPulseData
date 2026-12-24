#!/usr/bin/env python3
"""Straight-in minimums (DA / MDA, ft MSL) of every FAA instrument approach plate.

The FAA d-TPP plates are text PDFs with the minimums table in a fixed layout, so the numbers are read from the
word positions under the "CATEGORY" header: one row per line of minimums (S-ILS 1, LPV DA, LNAV/VNAV DA, LNAV MDA,
S-LOC 1, VOR / S-28 ...). Category A (the first column) is used. Circling rows are ignored.

Incremental: a plate is only downloaded and parsed again when its Content-Length / Last-Modified changed since the
previous run (the previous run's state is read from the published release).

Output (./iap):
  iap-mins.zlib        raw-DEFLATE JSON {"<FAA airport id>": [["<chart name>", [["LPV", 667], ["LNAV/VNAV", 894], ...]], ...]}
  iap-mins-state.zlib  raw-DEFLATE JSON {"<pdf>": [token, airport, chart name, [[label, ft], ...]]}  (change detection)
  iap-mins-meta.json   {"cycle": "...", "built": iso, "plates": N, "parsed": M, "withMins": K}
"""
import io, os, re, sys, json, zlib, datetime, urllib.request, concurrent.futures as cf, warnings
warnings.filterwarnings("ignore")
import pymupdf

OUT = "iap"
UA = {"User-Agent": "VektorDeckData-iap/1.0"}
ANCHOR = datetime.date(2026, 1, 22)   # an AIRAC effective date (cycle 2601)
REPO = "https://github.com/fzshwmdf4z-crypto/VektorDeckData/releases/download/iap-mins/"


def current_cycle(today=None):
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    e = ANCHOR + datetime.timedelta(days=28 * ((today - ANCHOR).days // 28))
    first = e
    while (first - datetime.timedelta(days=28)).year == e.year:
        first -= datetime.timedelta(days=28)
    return f"{e.year % 100:02d}{(e - first).days // 28 + 1:02d}"


def http(url, timeout=120):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def head(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA, method="HEAD"), timeout=60) as r:
            return f"{r.headers.get('Content-Length')}|{r.headers.get('Last-Modified')}"
    except Exception:
        return None


NUM = re.compile(r"^(\d{3,5})(?:/\d+)?(?:-.*)?$")
LABELS = ("S-ILS", "LPV", "GLS", "S-LOC", "LNAV", "LP", "CIRCLING", "DA", "MDA")


def minimums(page):
    words = page.get_text("words")
    cat = [w for w in words if w[4] == "CATEGORY"]
    if not cat:
        return []
    c = min(cat, key=lambda w: w[1])
    region = [w for w in words if c[1] - 6 <= w[1] <= c[1] + 125 and c[0] - 120 <= w[0] <= c[0] + 300 and w[4] != "CATEGORY"]
    rows = {}
    for w in region:
        rows.setdefault(round((w[1] + w[3]) / 2 / 3), []).append(w)
    texts = [[t[4] for t in sorted(v, key=lambda t: t[0])] for k, v in sorted(rows.items())]
    out = []
    for li, toks in enumerate(texts):
        for ti, t in enumerate(toks):
            up = t.upper()
            if not (up in LABELS or re.fullmatch(r"S-\d{1,2}[A-Z]?", up)):
                continue
            label = up
            if label == "DA":
                near = [x for k in range(max(0, li - 2), min(len(texts), li + 3)) for x in texts[k]]
                if "LNAV/" in near and "VNAV" in near:
                    label = "LNAV/VNAV"
                else:
                    continue
            if label in ("MDA", "CIRCLING"):
                continue
            nxt = texts[li + 1][:3] if li + 1 < len(texts) and not any(x.upper() in LABELS for x in texts[li + 1]) else []
            alt = None
            for u in toks[ti + 1:] + nxt:
                if u.upper() in ("DA", "MDA", "RWY", "NA"):
                    continue
                m = NUM.match(u)
                if m:
                    alt = int(m.group(1))
                    break
            if alt is not None and -100 <= alt <= 15000:
                out.append([label, alt])
    seen, res = set(), []
    for m in out:
        if tuple(m) not in seen:
            seen.add(tuple(m))
            res.append(m)
    return res


def plates(cycle):
    x = http(f"https://aeronav.faa.gov/d-tpp/{cycle}/xml_data/d-TPP_Metafile.xml", 300).decode("utf-8", "ignore")
    out = []
    for m in re.finditer(r'<airport_name [^>]*apt_ident="([^"]+)"[^>]*>(.*?)</airport_name>', x, re.S):
        for r in re.finditer(r"<record>(.*?)</record>", m.group(2), re.S):
            b = r.group(1)
            if "<chart_code>IAP</chart_code>" not in b:
                continue
            ua = re.search(r"<useraction>(.*?)</useraction>", b, re.S)
            if ua and ua.group(1).strip() == "D":
                continue
            name = re.search(r"<chart_name>(.*?)</chart_name>", b).group(1).strip()
            pdf = re.search(r"<pdf_name>(.*?)</pdf_name>", b).group(1).strip()
            if "COPTER" in name or "SA CAT" in name or "CAT II" in name or not pdf:
                continue
            out.append((m.group(1), name, pdf))
    return out


def load_state():
    try:
        raw = zlib.decompress(http(REPO + "iap-mins-state.zlib"), -15)
        return json.loads(raw)
    except Exception as ex:
        print("no previous state:", repr(ex)[:80], flush=True)
        return {}


def pack(obj):
    raw = json.dumps(obj, separators=(",", ":")).encode()
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(raw) + c.flush(), len(raw)


def main():
    os.makedirs(OUT, exist_ok=True)
    cycle = current_cycle()
    lst = plates(cycle)
    print(cycle, len(lst), "approach plates", flush=True)
    old = load_state()
    state, parsed = {}, 0

    def one(job):
        apt, name, pdf = job
        url = f"https://aeronav.faa.gov/d-tpp/{cycle}/{pdf}"
        tok = head(url)
        prev = old.get(pdf)
        if prev and tok and prev[0] == tok:
            return pdf, [tok, apt, name, prev[3]], False
        try:
            data = http(url)
            d = pymupdf.open(stream=data, filetype="pdf")
            return pdf, [tok or str(len(data)), apt, name, minimums(d[0])], True
        except Exception as ex:
            print("  fail", pdf, repr(ex)[:80], flush=True)
            return pdf, (prev if prev else None), False

    with cf.ThreadPoolExecutor(16) as ex:
        for pdf, rec, did in ex.map(one, lst):
            if rec is None:
                continue
            state[pdf] = rec
            parsed += did
    app = {}
    for pdf, (tok, apt, name, m) in state.items():
        if m:
            app.setdefault(apt, []).append([name, m])
    a, araw = pack(app)
    s, sraw = pack(state)
    open(os.path.join(OUT, "iap-mins.zlib"), "wb").write(a)
    open(os.path.join(OUT, "iap-mins-state.zlib"), "wb").write(s)
    json.dump({"cycle": cycle, "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "plates": len(state), "parsed": parsed, "withMins": sum(1 for v in state.values() if v[3])},
              open(os.path.join(OUT, "iap-mins-meta.json"), "w"))
    print(f"iap-mins: {len(state)} plates, {parsed} parsed this run, {sum(1 for v in state.values() if v[3])} with minimums, "
          f"{len(a)} bytes ({araw} raw)", flush=True)


if __name__ == "__main__":
    main()
