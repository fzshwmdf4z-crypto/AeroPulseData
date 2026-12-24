#!/usr/bin/env python3
"""Airport surface maps: runways, taxiways, aprons, stopways, special movement areas, hot spots, buildings, beacons and wind indicators of the
airports the FAA has mapped (about 230).

Source: the FAA Aeronautical Information Services "Airport Mapping" feature services (AM_*). Airports without a runway or taxiway are left out.

Output (./taxi):
  airports.zlib   raw-DEFLATE JSON {FAA id: {"icao", "bbox": [min lat, min lon, max lat, max lon], "rwy", "twy", "hot", "bld", "apr", "stp", "spc": [surface],
                                    "pts": [{"k": "bcn" | "wnd", "d": label, "la", "lo"}]}}
                  surface = {"d": designator, "o": open/closed, "p": [[lat, lon, lat, lon, ...] per ring], "s": surface type, "t": text}; s and t only if any
  taxi-meta.json  {"effective": date of the last edit, "expires": when to look again, "built", "airports", "idents", "format"}
"""
import concurrent.futures as cf, datetime, json, os, sys, time, urllib.parse, urllib.request, zlib

BASE = "https://services6.arcgis.com/ssFJjBXIUyZDrSYZ/arcgis/rest/services"
OUT, PAGE, FORMAT = "taxi", 2000, 3
UA = {"User-Agent": "VektorDeckData-taxi/1.0"}
ANCHOR = datetime.datetime(2026, 1, 22, 9, 1, tzinfo=datetime.timezone.utc)      # start of an FAA 28-day cycle

# service: (key, name field, operating-status field, surface field, text field, fields whose codes are written out)
SURFACES = {
    "AM_Runway": ("rwy", "RWY_ID", "RWY_OPER", "SURFACE", None),
    "AM_Taxiway": ("twy", "DESIGNATOR", "TWY_OPER", None, None),
    "AM_Hotspot": ("hot", "HOT_ID", None, None, "CS_TEXT"),
    "AM_Building": ("bld", "DESIGNATOR", None, None, None),
    "AM_Apron": ("apr", "DESIGNATOR", "APRON_OPER", "SURFACE", None),
    "AM_Stopway": ("stp", "STP_TYPE", None, "SURFACE", "RWY_END"),
    "AM_Special_Movement": ("spc", "MOVE_TYPE", None, None, None),
}
POINTS = {"AM_Beacon": ("bcn", "BCN_TYPE", None), "AM_Wind_Indicator": ("wnd", "WIND_TYPE", "LIGHTING")}
CODED_NAMES = {"STP_TYPE", "MOVE_TYPE"}                                           # names that are codes, too


def get(url, tries=4):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
                d = json.loads(r.read())
            if "error" in d:                                                     # ArcGIS reports errors with status 200
                raise RuntimeError(d["error"])
            return d
        except Exception as e:
            if k == tries - 1:
                raise
            print(f"{url[:120]}: {e!r}, trying again", flush=True)
            time.sleep(5 * (k + 1))


def layer(name):
    """(time of the last edit in ms, {field: {code: text}}, features) of one service."""
    info, root = get(f"{BASE}/{name}/FeatureServer/0?f=json"), f"{BASE}/{name}/FeatureServer/0/query?"
    codes = {f["name"]: {str(c["code"]): c["name"] for c in f["domain"]["codedValues"]} for f in info.get("fields", []) if (f.get("domain") or {}).get("codedValues")}
    count, out = get(root + "where=1%3D1&returnCountOnly=true&f=json")["count"], []
    fields = [f for f in (SURFACES.get(name) or POINTS[name])[1:] if f]
    while len(out) < count:
        page = get(root + urllib.parse.urlencode({"where": "1=1", "outFields": ",".join(["FAA_ID", "ICAO_ID"] + fields), "f": "geojson", "orderByFields": "OBJECTID",
                                                  "resultOffset": len(out), "resultRecordCount": PAGE}))["features"]
        if not page:
            raise RuntimeError(f"{name}: {len(out)} of {count} features")
        out += page
    print(f"{name}: {len(out)}", flush=True)
    return (info.get("editingInfo") or {}).get("lastEditDate"), codes, out


def text(v):
    return "" if v is None else str(v).strip()


def rings(g):
    """Every ring of a Polygon or MultiPolygon as [lat, lon, lat, lon, ...]; 6 decimals are 0.1 m."""
    c = (g or {}).get("coordinates") or []
    polys = {"Polygon": [c], "MultiPolygon": c}.get((g or {}).get("type"), [])
    flat = [[round(v, 6) for p in ring if len(p) >= 2 for v in (p[1], p[0])] for poly in polys for ring in poly]
    return [r for r in flat if len(r) >= 6]


def convert(layers):
    """{service: (edit time, codes, features)} -> {FAA id: airport}"""
    airports = {}

    def airport(p):
        fid = text(p.get("FAA_ID"))
        a = airports.setdefault(fid, {"icao": "", "bbox": [], **{k: [] for k in ("rwy", "twy", "hot", "bld", "apr", "stp", "spc", "pts")}})
        a["icao"] = a["icao"] or text(p.get("ICAO_ID"))
        return a

    def grow(a, lats, lons):
        b = a["bbox"] or [90, 180, -90, -180]
        a["bbox"] = [min(b[0], *lats), min(b[1], *lons), max(b[2], *lats), max(b[3], *lons)]

    for name, (key, nm, oper, surf, note) in SURFACES.items():
        _, codes, features = layers[name]
        for f in features:
            p = f.get("properties") or {}
            rs = rings(f.get("geometry"))
            if not text(p.get("FAA_ID")) or not rs:
                continue

            def words(field):
                v = text(p.get(field))
                return codes.get(field, {}).get(v, v)
            s = {"d": words(nm) if nm in CODED_NAMES else text(p.get(nm)), "o": words(oper) if oper else "", "p": rs}
            if surf and words(surf):
                s["s"] = words(surf)
            if note and text(p.get(note)):
                s["t"] = text(p.get(note))
            a = airport(p)
            a[key].append(s)
            for r in rs:
                grow(a, r[0::2], r[1::2])
    for name, (key, kind, light) in POINTS.items():
        _, codes, features = layers[name]
        for f in features:
            p, c = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or []
            if not text(p.get("FAA_ID")) or len(c) < 2:
                continue
            v = text(p.get(kind))
            label = codes.get(kind, {}).get(v) or ("Beacon" if key == "bcn" else v or "Wind indicator")
            if light and text(p.get(light)).upper() == "YES":
                label += " (lit)"
            a, la, lo = airport(p), round(c[1], 6), round(c[0], 6)
            a["pts"].append({"k": key, "d": label, "la": la, "lo": lo})
            grow(a, [la], [lo])
    return {k: a for k, a in sorted(airports.items()) if a["rwy"] or a["twy"]}


def main():
    names = [*SURFACES, *POINTS]
    with cf.ThreadPoolExecutor(4) as ex:
        layers = dict(zip(names, ex.map(layer, names)))
    airports = convert(layers)
    if len(airports) < 150:
        sys.exit(f"only {len(airports)} airports: the source is not complete")
    now, edited = datetime.datetime.now(datetime.timezone.utc), max(e for e, _, _ in layers.values() if e)
    again = ANCHOR + datetime.timedelta(days=28 * ((now - ANCHOR) // datetime.timedelta(days=28) + 1))
    os.makedirs(OUT, exist_ok=True)
    z = zlib.compressobj(9, zlib.DEFLATED, -15)
    blob = z.compress(json.dumps(airports, separators=(",", ":"), ensure_ascii=False).encode()) + z.flush()
    with open(f"{OUT}/airports.zlib", "wb") as f:
        f.write(blob)
    with open(f"{OUT}/taxi-meta.json", "w") as f:
        json.dump({"effective": datetime.datetime.fromtimestamp(edited / 1000, datetime.timezone.utc).date().isoformat(), "expires": again.strftime("%Y-%m-%dT%H:%MZ"),
                   "built": now.isoformat(timespec="seconds"), "airports": len(airports), "idents": list(airports), "format": FORMAT}, f)
    print(f"{len(airports)} airports, {len(blob)} bytes")


if __name__ == "__main__":
    main()
