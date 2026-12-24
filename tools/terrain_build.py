#!/usr/bin/env python3
"""Terrain tiles for the whole US: the 50 states, Puerto Rico, the US Virgin Islands, Guam, the Northern Marianas and American Samoa,
each with one tile (1 degree) of margin into the neighbouring country or sea.

Sources, both about 30 m (1 arc-second), elevations in metres:
  south of N60   NASA SRTM GL1 v003, void-filled, as mirrored publicly by OpenTopography
                 https://opentopography.s3.sdsc.edu/raster/SRTM_GL1/SRTM_GL1_srtm/N42W074.tif   (named by the south-west corner)
  N60 and north  USGS 3D Elevation Program (SRTM has no data there: northern Alaska)
                 https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1/TIFF/current/n62w150/USGS_1_n62w150.tif   (north-west corner)
                 also used for land south of N60 that SRTM lacks (Nunivak Island, N59)
Each 1x1 degree tile is reduced to 1200x1200 cells of 3 arc-seconds (~90 m), taking the MAXIMUM of each
3x3 block so peaks are never under-reported. Elevations are metres (int16), row 0 = north edge.
Output (./out): <name>.ter (raw DEFLATE of row-delta int16 LE), terrain-index.json

TERRAIN_AREA=northeast builds only N40-N47, W080-W067 (the old release).
"""
import concurrent.futures as cf, datetime, io, json, os, sys, time, urllib.error, urllib.request, zlib
import numpy as np
import tifffile

SRTM = "https://opentopography.s3.sdsc.edu/raster/SRTM_GL1/SRTM_GL1_srtm/"
USGS = "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1/TIFF/current/"

# Latitude of the south edge: first and last longitude (west edge) of each run of tiles. Made from the US Census state outlines
# (cb_2023_us_state_20m) plus the territories, widened by one tile on every side. Tiles that are all sea do not exist at the source.
ROWS = {
    -16: [(-172, -169)],
    -15: [(-172, -169)],
    -14: [(-172, -169)],
    12: [(143, 145)],
    13: [(143, 146)],
    14: [(143, 146)],
    15: [(143, 146)],
    16: [(-69, -64), (144, 146)],
    17: [(-157, -155), (-69, -64)],
    18: [(-158, -154), (-69, -64)],
    19: [(-159, -154), (-69, -64)],
    20: [(-162, -154)],
    21: [(-162, -155)],
    22: [(-162, -156)],
    23: [(-162, -159), (-84, -80)],
    24: [(-99, -97), (-84, -80)],
    25: [(-101, -97), (-84, -80)],
    26: [(-101, -96), (-84, -80)],
    27: [(-105, -95), (-91, -89), (-84, -80)],
    28: [(-106, -89), (-87, -80)],
    29: [(-107, -80)],
    30: [(-115, -80)],
    31: [(-120, -79)],
    32: [(-122, -77)],
    33: [(-122, -76)],
    34: [(-123, -75)],
    35: [(-124, -75)],
    36: [(-124, -75)],
    37: [(-125, -74)],
    38: [(-126, -74)],
    39: [(-126, -71)],
    40: [(-126, -69)],
    41: [(-126, -69)],
    42: [(-126, -68)],
    43: [(-126, -66)],
    44: [(-126, -66)],
    45: [(-126, -82), (-78, -66)],
    46: [(-126, -83), (-76, -67)],
    47: [(-126, -83), (-72, -67)],
    48: [(-126, -87), (-71, -67)],
    49: [(-126, -88)],
    50: [(-180, -175), (-124, -114), (-111, -107), (-100, -94), (176, 179)],
    51: [(-180, -168), (171, 179)],
    52: [(-180, -166), (171, 179)],
    53: [(-180, -180), (-178, -159), (-135, -130), (171, 179)],
    54: [(-171, -155), (-136, -129), (171, 173)],
    55: [(-171, -153), (-137, -129)],
    56: [(-172, -169), (-165, -152), (-138, -129)],
    57: [(-172, -169), (-164, -151), (-140, -130)],
    58: [(-172, -147), (-145, -132)],
    59: [(-175, -172), (-169, -133)],
    60: [(-175, -172), (-169, -134)],
    61: [(-175, -139)],
    62: [(-173, -141)],
    63: [(-173, -141)],
    64: [(-173, -141)],
    65: [(-170, -141)],
    66: [(-170, -141)],
    67: [(-168, -141)],
    68: [(-168, -141)],
    69: [(-168, -141)],
    70: [(-165, -141)],
    71: [(-164, -142)],
    72: [(-159, -154)],
}


def name(lat, lon):
    return f"{'N' if lat >= 0 else 'S'}{abs(lat):02d}{'W' if lon < 0 else 'E'}{abs(lon):03d}"


def wanted(area="us"):
    if area == "northeast":
        return [(lat, lon) for lat in range(40, 48) for lon in range(-80, -66)]
    return [(lat, lon) for lat, runs in ROWS.items() for a, b in runs for lon in range(a, b + 1)]


def url(lat, lon, usgs=False):
    if lat < 60 and not usgs:
        return SRTM + name(lat, lon) + ".tif"
    n = f"n{lat + 1:02d}{'w' if lon < 0 else 'e'}{abs(lon):03d}"
    return f"{USGS}{n}/USGS_1_{n}.tif"


def fetch(u, tries=5):
    """The file, or None when the source has no such tile. Any other failure is an error: a tile must never go missing unnoticed."""
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "VektorDeckData-terrain/2.0"}), timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except Exception as e:
            err = e
        time.sleep(3 * (k + 1))
    raise RuntimeError(f"{u}: {err!r}")


def reduce(a):
    """1 arc-second samples (3601x3601 SRTM; 3612x3612 USGS, which has 6 extra on every side) to 1200x1200 cells, each the highest of 3x3."""
    if a.shape == (3612, 3612):
        a = np.rint(a[6:3606, 6:3606])
    elif a.shape == (3601, 3601):
        a = a[:3600, :3600]
    else:
        raise ValueError(f"unexpected size {a.shape}")
    a = np.where(a < -1000, 0, a)                   # voids / nodata
    return np.clip(a.reshape(1200, 3, 1200, 3).max(axis=(1, 3)), -500, 9000).astype(np.int16)


def encode(g):
    d = g.copy()
    d[:, 1:] = (g[:, 1:].astype(np.int32) - g[:, :-1].astype(np.int32)).astype(np.int16)
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(d.astype("<i2").tobytes()) + c.flush()


def one(tile):
    lat, lon = tile
    data = fetch(url(lat, lon)) or (fetch(url(lat, lon, usgs=True)) if lat < 60 else None)
    if data is None:
        return None
    g = reduce(tifffile.imread(io.BytesIO(data)))
    if g.max() <= 0:
        return None                                 # all water
    n, blob = name(lat, lon), encode(g)
    with open(f"out/{n}.ter", "wb") as f:
        f.write(blob)
    return {"name": n, "lat": lat, "lon": lon, "size": 1200, "bytes": len(blob), "maxM": int(g.max())}


def main(area=None):
    area = area or os.environ.get("TERRAIN_AREA", "us")
    os.makedirs("out", exist_ok=True)
    todo, tiles = wanted(area), []
    with cf.ProcessPoolExecutor(3) as ex:
        for i, t in enumerate(ex.map(one, todo), 1):
            if t:
                tiles.append(t)
            if i % 100 == 0:
                print(f"{i} of {len(todo)} looked at, {len(tiles)} tiles", flush=True)
    if area == "us" and len(tiles) < 1200:
        sys.exit(f"only {len(tiles)} tiles: a source has moved or lost data")
    json.dump({"region": "Whole US" if area == "us" else "Northeast US (N40–N47, W080–W067)",
               "source": "NASA SRTM GL1 v003 1 arc-second, void-filled (OpenTopography mirror)" + ("; USGS 3DEP north of 60°N and where SRTM has no data" if area == "us" else ""),
               "resolution": "3 arc-seconds (~90 m), max of 3x3 1-arc-second samples",
               "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "tiles": tiles}, open("out/terrain-index.json", "w"))
    print("tiles:", len(tiles), "total bytes:", sum(t["bytes"] for t in tiles))


if __name__ == "__main__":
    main()
