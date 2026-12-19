#!/usr/bin/env python3
"""FAA Digital Obstacle File (DOF) -> compact binary for the METARs app.

Source: https://aeronav.faa.gov/Obst_Data/DOF_YYMMDD.zip (published every 56 days, Tuesdays).
Output (./out): dof.bin.z (raw DEFLATE), dof-meta.json
Record (14 bytes, little endian): int32 lat*1e5, int32 lon*1e5, uint16 AGL ft, uint16 AMSL ft, uint8 type index, uint8 flags
An AMSL height below sea level (California's Imperial Valley) is written as 0: the field has no sign, and 0 is the safe side.
flags: bit0 lighted, bit1 verified, bit2 marked
"""
import datetime, io, json, os, re, struct, sys, urllib.request, zipfile, zlib

ANCHOR = datetime.date(2026, 11, 22)        # DOF_261122 currency date
LINE = re.compile(r"^([0-9A-Z]{2}-\d{6}) ([OU]) (\w\w) ([A-Z ]{2}) (.{16}) (\d\d) (\d\d) (\d\d\.\d\d)([NS]) (\d{3}) (\d\d) (\d\d\.\d\d)([EW]) (.{18}) ?(\d+) +(\d{5}) (-\d{4}|\d{5}) (\w) (\w)? *(\w)? *(\w)?")

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "METARs-iOS-dof/1.0"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()

def candidates(today):
    n = (today - ANCHOR).days // 56
    out = []
    for k in (n, n - 1, n - 2):
        d = ANCHOR + datetime.timedelta(days=56 * k)
        out.append(d)
    return out

def main():
    today = datetime.datetime.now(datetime.timezone.utc).date()
    data = None
    for d in candidates(today):
        name = f"DOF_{d.strftime('%y%m%d')}.zip"
        try:
            data = fetch(f"https://aeronav.faa.gov/Obst_Data/{name}")
            currency = d
            print("using", name)
            break
        except Exception as e:
            print("not available:", name, e)
    if data is None:
        sys.exit("no DOF found")
    z = zipfile.ZipFile(io.BytesIO(data))
    types, tindex = [], {}
    recs = []
    bad = 0
    # DOF.DAT holds every record; the other files in the zip repeat them by state and country.
    for n in [x for x in z.namelist() if x.upper() == "DOF.DAT"]:
        for line in z.read(n).decode("latin-1").splitlines():
            m = LINE.match(line)
            if not m:
                if re.match(r"^[0-9A-Z]{2}-\d{6}", line):
                    bad += 1
                continue
            lat = int(m.group(6)) + int(m.group(7)) / 60 + float(m.group(8)) / 3600
            if m.group(9) == "S": lat = -lat
            lon = int(m.group(10)) + int(m.group(11)) / 60 + float(m.group(12)) / 3600
            if m.group(13) == "W": lon = -lon
            typ = m.group(14).strip()
            if typ not in tindex:
                tindex[typ] = len(types); types.append(typ)
            agl, amsl = int(m.group(16)), int(m.group(17))
            lit = m.group(18) not in ("N", "U")
            flags = (1 if lit else 0) | (2 if m.group(2) == "O" else 0) | (4 if (m.group(21) or "N") not in ("N", "U") else 0)
            recs.append(struct.pack("<iiHHBB", round(lat * 1e5), round(lon * 1e5), min(agl, 65535), min(max(amsl, 0), 65535),
                                    tindex[typ] if tindex[typ] < 255 else 254, flags))
    if len(recs) < 500_000 or bad > 100:
        sys.exit(f"the file was not read properly: {len(recs)} records, {bad} unreadable")
    raw = b"".join(recs)
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    blob = c.compress(raw) + c.flush()
    os.makedirs("out", exist_ok=True)
    open("out/dof.bin.z", "wb").write(blob)
    nxt = currency + datetime.timedelta(days=56)
    meta = {"currency": currency.isoformat(), "file": f"DOF_{currency.strftime('%y%m%d')}.zip",
            "count": len(recs), "types": types,
            "nextCurrency": nxt.isoformat(),
            "nextRelease": (nxt + datetime.timedelta(days=2)).isoformat(),
            "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    json.dump(meta, open("out/dof-meta.json", "w"))
    print("obstacles:", len(recs), "unparsed:", bad, "bytes:", len(blob), "types:", len(types))

if __name__ == "__main__":
    main()
