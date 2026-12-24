#!/usr/bin/env python3
"""Index of the FAA terminal procedures (d-TPP): which charts every airport has, and the name of each chart's PDF.

Source: https://aeronav.faa.gov/d-tpp/<cycle>/xml_data/d-tpp_Metafile.xml (about 16 MB). Charts marked deleted are left out.

Output (./tpp):
  tpp.zlib       raw-DEFLATE JSON {"cycle", "from", "to", "airports": [{"ident", "icao", "name", "city", "state", "military",
                                   "charts": [{"code", "name", "pdf"}]}]}
  tpp-meta.json  {"cycle", "from", "to", "airports", "charts", "built"}
"""
import datetime, json, os, sys, time, urllib.request, zlib
import xml.etree.ElementTree as ET

OUT = "tpp"
UA = {"User-Agent": "VektorDeckData-tpp/1.0"}
ANCHOR = datetime.datetime(2026, 1, 22, 9, 1, tzinfo=datetime.timezone.utc)      # cycle 2601 takes effect


def cycle(now=None):
    """Code (YYNN) of the cycle in effect; cycles change at 0901Z."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    start = ANCHOR + datetime.timedelta(days=28 * ((now - ANCHOR) // datetime.timedelta(days=28)))
    return f"{start.year % 100:02d}{(start.timetuple().tm_yday - 1) // 28 + 1:02d}"


def fetch(url, tries=4):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
                return r.read()
        except Exception as e:
            if k == tries - 1:
                raise
            print(f"{url}: {e!r}, trying again", flush=True)
            time.sleep(5 * (k + 1))


def parse(xml):
    root, airports = ET.fromstring(xml), []
    for state in root.iter("state_code"):
        for city in state.iter("city_name"):
            for a in city.iter("airport_name"):
                charts = []
                for r in a.iter("record"):
                    f = {e.tag: (e.text or "").strip() for e in r}
                    if f.get("useraction") != "D" and f.get("pdf_name"):
                        charts.append({"code": f.get("chart_code", ""), "name": f.get("chart_name", ""), "pdf": f["pdf_name"]})
                airports.append({"ident": a.get("apt_ident", ""), "icao": a.get("icao_ident", ""), "name": a.get("ID", ""), "city": city.get("ID", ""),
                                 "state": state.get("ID", ""), "military": a.get("military") == "Y", "charts": charts})
    return {"cycle": root.get("cycle", ""), "from": root.get("from_edate", ""), "to": root.get("to_edate", ""), "airports": airports}


def main():
    c = cycle()
    index = parse(fetch(f"https://aeronav.faa.gov/d-tpp/{c}/xml_data/d-tpp_Metafile.xml"))
    charts = sum(len(a["charts"]) for a in index["airports"])
    if index["cycle"] != c or len(index["airports"]) < 2000 or charts < 15000:
        sys.exit(f"not a complete index of cycle {c}: cycle {index['cycle']!r}, {len(index['airports'])} airports, {charts} charts")
    os.makedirs(OUT, exist_ok=True)
    z = zlib.compressobj(9, zlib.DEFLATED, -15)
    blob = z.compress(json.dumps(index, separators=(",", ":"), ensure_ascii=False).encode()) + z.flush()
    with open(f"{OUT}/tpp.zlib", "wb") as f:
        f.write(blob)
    with open(f"{OUT}/tpp-meta.json", "w") as f:
        json.dump({"cycle": c, "from": index["from"], "to": index["to"], "airports": len(index["airports"]), "charts": charts,
                   "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}, f)
    print(f"cycle {c}: {len(index['airports'])} airports, {charts} charts, {len(blob)} bytes")


if __name__ == "__main__":
    main()
