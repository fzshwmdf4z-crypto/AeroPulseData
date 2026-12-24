#!/usr/bin/env python3
"""Georeference FAA d-TPP Airport Diagram PDFs.

The FAA publishes Airport Diagram PDFs as plain vector drawings with no coordinates. They are drawn to scale
with the runways as long black bars, so each diagram can be registered against the surveyed runway-end
coordinates in the FAA NASR data: find the runway bars in the PDF, fit a similarity transform (scale, rotation,
translation) that lands every NASR runway end on a bar end, and emit page control points for that PDF.

Checked against the FAA Airport Mapping polygons (227 airports): 96 % of diagrams land on the real taxiways and
runways; the rest were single-runway charts rotated ~90 deg whose orientation is ambiguous, which this script
detects and SKIPS (no georeference rather than a wrong one).

Output (./apd):
  apd-geo.zlib       raw-DEFLATE JSON {"<byteCount>-<adler32hex>": {"id": FAA id, "bb": [x0,y0,x1,y1],
                       "p": [[pageX, pageY, lat, lon] x4]}}   (page coords = PDF user space, y up)
  apd-geo-meta.json  {"cycles": [...], "built": iso, "count": N, "skipped": M}
Keys are the byte length and Adler-32 of the exact PDF, so a phone applies the points only to the same bytes.
"""
import io, os, re, sys, json, math, zlib, datetime, urllib.request, concurrent.futures as cf, warnings
warnings.filterwarnings("ignore")
import numpy as np
import pymupdf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nasr_build

OUT = "apd"
UA = {"User-Agent": "VektorDeckData-apd/1.0"}
ANCHOR = datetime.date(2026, 1, 22)   # an AIRAC effective date (cycle 2601)


def cycles(today=None):
    """d-TPP cycle codes (YYNN) for the current and the next cycle."""
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    cur = ANCHOR + datetime.timedelta(days=28 * ((today - ANCHOR).days // 28))
    out = []
    for e in (cur, cur + datetime.timedelta(days=28)):
        first = e
        while (first - datetime.timedelta(days=28)).year == e.year:
            first -= datetime.timedelta(days=28)
        out.append(f"{e.year % 100:02d}{(e - first).days // 28 + 1:02d}")
    return out


def http(url, timeout=120):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def local(lat0, lon0):
    c = math.cos(math.radians(lat0))
    return (lambda la, lo: ((lo - lon0) * 111320 * c, (la - lat0) * 110574),
            lambda x, y: (lat0 + y / 110574, lon0 + x / (111320 * c)))


def pdf_runways(page, min_len=40, min_aspect=9):
    out = []
    for d in page.get_drawings():
        f = d.get("fill")
        if f is None or d.get("type") == "s" or max(f) > 0.3:
            continue
        pts = []
        for it in d["items"]:
            if it[0] == "l": pts += [it[1], it[2]]
            elif it[0] == "re": r = it[1]; pts += [r.tl, r.tr, r.br, r.bl]
            elif it[0] == "qu": q = it[1]; pts += [q.ul, q.ur, q.lr, q.ll]
            elif it[0] == "c": pts += [it[1], it[4]]
        if len(pts) < 3:
            continue
        P = np.array([(p.x, -p.y) for p in pts])
        m = P.mean(0)
        w, v = np.linalg.eigh(np.cov((P - m).T))
        u, n = v[:, 1], v[:, 0]
        proj, wid = (P - m) @ u, (P - m) @ n
        L, W = proj.max() - proj.min(), wid.max() - wid.min()
        if L >= min_len and W > 0.3 and L / W >= min_aspect:
            out.append((m + u * proj.min(), m + u * proj.max()))
    return out


def similarity(Z, W):
    Z, W = np.asarray(Z, complex), np.asarray(W, complex)
    zm, wm = Z.mean(), W.mean()
    a = (np.conj(Z - zm) * (W - wm)).sum() / (np.abs(Z - zm) ** 2).sum()
    return a, wm - a * zm


def fit(cands, ends):
    """Best (a, b, rot, matched, ambiguous) mapping local-metre complex coords to page coords, or None."""
    ends = sorted(ends, key=lambda e: -abs(e[0] - e[1]))
    cands = [(complex(*p), complex(*q)) for p, q in cands]
    results = []
    for (c1, c2) in cands:
        for order in ((c1, c2), (c2, c1)):
            a, b = similarity(ends[0], order)
            s = abs(a)
            if not (0.005 < s < 0.5):
                continue
            rot = math.degrees(math.atan2(a.imag, a.real))
            err, matched = 0.0, 0
            for e in ends:
                pe = [a * e[0] + b, a * e[1] + b]
                bd = min(min(abs(pe[0] - d1) + abs(pe[1] - d2), abs(pe[0] - d2) + abs(pe[1] - d1)) for d1, d2 in cands)
                if bd < 0.06 * abs(e[0] - e[1]) * s + 3:
                    matched += 1
                    err += bd / s
            if matched:
                results.append((matched, err / matched, rot, a, b))
    if not results:
        return None
    top = max(r[0] for r in results)
    best = sorted((r for r in results if r[0] == top), key=lambda r: (round(r[1] / 3), abs(r[2])))[0]
    # the same fit turned 180 deg (swapped runway ends) is equally good -> orientation is a guess
    twin = any(r[0] == top and abs(((r[2] - best[2] + 180) % 360) - 180) > 150 and abs(r[1] - best[1]) < 4 for r in results)
    a, b = best[3], best[4]
    # least-squares refinement on matched ends
    Z, W = [], []
    for e in ends:
        pe = [a * e[0] + b, a * e[1] + b]
        bd, bo = 1e9, None
        for d1, d2 in cands:
            for o in ((d1, d2), (d2, d1)):
                dd = abs(pe[0] - o[0]) + abs(pe[1] - o[1])
                if dd < bd: bd, bo = dd, o
        if bd < 0.06 * abs(e[0] - e[1]) * abs(a) + 3:
            Z += list(e); W += list(bo)
    if len(Z) >= 2:
        a, b = similarity(Z, W)
    return a, b, math.degrees(math.atan2(a.imag, a.real)), top, twin


def register(data, runways):
    """runways: {rwy_id: {"ends": [[id, lat, lon, hdg], ...]}} -> record dict or None."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    page = doc[0]
    if page.rotation != 0:
        return None
    pts = [(e[1], e[2]) for r in runways.values() for e in r["ends"]]
    lat0, lon0 = float(np.mean([p[0] for p in pts])), float(np.mean([p[1] for p in pts]))
    to_xy, from_xy = local(lat0, lon0)
    ends = [[complex(*to_xy(e[1], e[2])) for e in r["ends"][:2]] for r in runways.values() if len(r["ends"]) >= 2]
    if not ends:
        return None
    f = fit(pdf_runways(page), ends)
    if not f:
        return None
    a, b, rot, matched, twin = f
    if twin and abs(rot) >= 60:      # orientation guess is only trustworthy when the chart is roughly north-up
        return None
    inv_ctm = ~page.transformation_matrix
    r = page.rect
    corners = [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
    p, bx, by = [], [], []
    for (x, y) in corners:
        z = (complex(x, -y) - b) / a
        lat, lon = from_xy(z.real, z.imag)
        u = pymupdf.Point(x, y) * inv_ctm
        p.append([round(float(u.x), 2), round(float(u.y), 2), round(float(lat), 7), round(float(lon), 7)])
        bx.append(u.x); by.append(u.y)
    return {"bb": [round(float(min(bx)), 2), round(float(min(by)), 2), round(float(max(bx)), 2), round(float(max(by)), 2)], "p": p}


def apd_list(cycle):
    x = http(f"https://aeronav.faa.gov/d-tpp/{cycle}/xml_data/d-TPP_Metafile.xml", 300).decode("utf-8", "ignore")
    out = {}
    for m in re.finditer(r'<airport_name [^>]*apt_ident="([^"]+)"[^>]*>(.*?)</airport_name>', x, re.S):
        c = re.search(r'<chart_code>APD</chart_code>\s*<chart_name>AIRPORT DIAGRAM</chart_name>\s*<useraction>.*?</useraction>\s*<pdf_name>(.*?)</pdf_name>', m.group(2), re.S)
        if c:
            out[m.group(1)] = c.group(1)
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    cyc = cycles()
    print("cycles", cyc, flush=True)
    eff = nasr_build.effective()
    apt = nasr_build.fetch_group(eff.strftime("%d_%b_%Y"), "APT")
    rw = {}
    for r in apt["APT_RWY"]:
        rw.setdefault(r["ARPT_ID"], {}).setdefault(r["RWY_ID"], {"ends": []})
    for e in apt["APT_RWY_END"]:
        la, lo = nasr_build.num(e.get("LAT_DECIMAL")), nasr_build.num(e.get("LONG_DECIMAL"))
        if la is not None and lo is not None:
            rw.setdefault(e["ARPT_ID"], {}).setdefault(e["RWY_ID"], {"ends": []})["ends"].append([e["RWY_END_ID"], la, lo, None])

    out, skipped = {}, 0

    def one(job):
        cycle, ident, pdf = job
        try:
            data = http(f"https://aeronav.faa.gov/d-tpp/{cycle}/{pdf}")
            runways = {k: v for k, v in rw.get(ident, {}).items() if v["ends"]}
            rec = register(data, runways) if runways else None
            return ident, data, rec
        except Exception as ex:
            print("  fail", ident, repr(ex)[:80], flush=True)
            return ident, None, None

    for cycle in cyc:
        try:
            lst = apd_list(cycle)
        except Exception as ex:
            print("cycle", cycle, "not available:", ex, flush=True)
            continue
        print(cycle, len(lst), "airport diagrams", flush=True)
        with cf.ThreadPoolExecutor(6) as ex:
            for ident, data, rec in ex.map(one, [(cycle, i, p) for i, p in lst.items()]):
                if rec is None:
                    skipped += 1
                    continue
                rec["id"] = ident
                out[f"{len(data)}-{zlib.adler32(data):08x}"] = rec
        print(cycle, "georeferenced so far", len(out), "skipped", skipped, flush=True)

    raw = json.dumps(out, separators=(",", ":")).encode()
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    open(os.path.join(OUT, "apd-geo.zlib"), "wb").write(c.compress(raw) + c.flush())
    json.dump({"cycles": cyc, "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "count": len(out), "skipped": skipped}, open(os.path.join(OUT, "apd-geo-meta.json"), "w"))
    print(f"apd-geo: {len(out)} diagrams georeferenced, {skipped} skipped, {len(raw)} bytes raw", flush=True)


if __name__ == "__main__":
    main()
