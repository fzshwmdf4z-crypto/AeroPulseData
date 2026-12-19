#!/usr/bin/env python3
"""Tests for the pure parts of the data pipelines: AIRAC cycle dates, CIFP coordinate / altitude / approach-name decoding,
airspace ring simplification, and the airport-diagram georeferencing fit (on a synthetic diagram).

Run: pip install pymupdf numpy && python3 tests/test_pipelines.py
"""
import os, sys, math, datetime, unittest, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import nasr_build, cifp_build, aero_build, apd_georef, dof_build, taxi_build, terrain_build, tpp_index
import numpy as np
import pymupdf


class Obstacles(unittest.TestCase):
    US = "06-327052 U US CA EL CENTRO        32 49 19.30N 115 35 44.35W TOWER              1 00041 -0008 U 4 D U 2026AWP10614OE C 2026224 "
    PR = "PR-000002 O PR    ARECIBO          18 28 45.00N 066 41 15.00W TOWER              1 00225 00258 R 4 D M                C 1990267 "

    def test_territories_and_heights_below_sea_level_are_read(self):
        a, b = dof_build.LINE.match(self.US), dof_build.LINE.match(self.PR)
        self.assertEqual((a.group(14).strip(), int(a.group(16)), int(a.group(17))), ("TOWER", 41, -8))
        self.assertEqual((b.group(1), b.group(6), b.group(10), int(b.group(16)), int(b.group(17)), b.group(18)), ("PR-000002", "18", "066", 225, 258, "R"))


class Terrain(unittest.TestCase):
    def test_every_part_of_the_us_is_covered_once(self):
        t = terrain_build.wanted()
        self.assertEqual(len(t), len(set(t)))
        for place, lat, lon in [("Key West", 24, -82), ("Seattle", 47, -123), ("Boston", 42, -72), ("Denver", 39, -105), ("Utqiagvik", 71, -157), ("Attu", 52, 173),
                                ("Adak", 51, -177), ("Honolulu", 21, -158), ("San Juan", 18, -67), ("St Croix", 17, -65), ("Guam", 13, 144), ("Saipan", 15, 145),
                                ("Pago Pago", -15, -171)]:
            self.assertIn((lat, lon), t, place)
        self.assertEqual(len(terrain_build.wanted("northeast")), 112)

    def test_names_and_sources(self):
        self.assertTrue(terrain_build.url(59, -152).endswith("SRTM_GL1_srtm/N59W152.tif"))
        self.assertTrue(terrain_build.url(61, -150).endswith("n62w150/USGS_1_n62w150.tif"))
        self.assertEqual(terrain_build.name(-15, -171), "S15W171")

    def test_land_that_srtm_lacks_comes_from_the_usgs(self):
        asked, keep = [], terrain_build.fetch
        terrain_build.fetch = lambda u: asked.append(u)                  # nothing anywhere: sea
        try:
            self.assertIsNone(terrain_build.one((59, -167)))
            self.assertIsNone(terrain_build.one((61, -150)))
        finally:
            terrain_build.fetch = keep
        self.assertEqual([u.rsplit("/", 1)[1] for u in asked], ["N59W167.tif", "USGS_1_n60w167.tif", "USGS_1_n62w150.tif"])

    def test_the_highest_sample_survives_and_the_usgs_margin_is_cut(self):
        s = np.zeros((3601, 3601), np.int16); s[4, 7] = 500; s[10, 10] = -32768
        self.assertEqual(terrain_build.reduce(s)[1, 2], 500)
        u = np.zeros((3612, 3612), np.float32); u[6, 6] = 99.6; u[0, 0] = 5000; u[20, 20] = -999999
        g = terrain_build.reduce(u)
        self.assertEqual((g[0, 0], g.max(), g.min()), (100, 100, 0))


class Cycles(unittest.TestCase):
    def test_nasr_effective_date_steps_every_28_days(self):
        d = datetime.date
        self.assertEqual(nasr_build.effective(d(2026, 1, 22)), d(2026, 1, 22))
        self.assertEqual(nasr_build.effective(d(2026, 2, 18)), d(2026, 1, 22))
        self.assertEqual(nasr_build.effective(d(2026, 2, 19)), d(2026, 2, 19))
        self.assertEqual(nasr_build.effective(d(2026, 12, 7)), d(2026, 11, 26))
        self.assertEqual((nasr_build.effective(d(2027, 6, 1)) - d(2026, 1, 22)).days % 28, 0)

    def test_dtpp_cycle_codes(self):
        d = datetime.date
        self.assertEqual(apd_georef.cycles(d(2026, 12, 7)), ["2612", "2613"])
        self.assertEqual(apd_georef.cycles(d(2026, 1, 22))[0], "2601")
        self.assertEqual(apd_georef.cycles(d(2026, 12, 24))[0], "2613")
        self.assertEqual(apd_georef.cycles(d(2026, 12, 24))[1], "2701")


class PlateIndex(unittest.TestCase):
    def test_cycle_changes_at_0901z(self):
        t = lambda *a: datetime.datetime(*a, tzinfo=datetime.timezone.utc)
        self.assertEqual([tpp_index.cycle(t(*a)) for a in ((2026, 12, 24, 9, 0), (2026, 12, 24, 9, 1), (2027, 1, 21, 9, 1), (2026, 1, 22, 9, 1), (2026, 1, 22, 9, 0))],
                         ["2612", "2613", "2701", "2601", "2513"])

    def test_charts_of_each_airport(self):
        rec = "<record><chart_code>%s</chart_code><chart_name>%s</chart_name><useraction>%s</useraction><pdf_name>%s</pdf_name></record>"
        x = ('\ufeff<?xml version="1.0" encoding="utf-8"?><digital_tpp cycle="2612" from_edate="a" to_edate="b"><state_code ID="AK"><city_name ID="ADAK ISLAND">'
             '<airport_name ID="ADAK" military="N" apt_ident="ADK" icao_ident="PADK">' + rec % ("IAP", " RNAV (GPS) RWY 23 &amp; 5", "", "1.PDF") + rec % ("IAP", "OLD", "D", "2.PDF")
             + rec % ("DP", "NO FILE", "C", "") + '</airport_name><airport_name ID="NONE" military="Y" apt_ident="X" icao_ident=""/></city_name></state_code></digital_tpp>')
        i = tpp_index.parse(x.encode())
        self.assertEqual((i["cycle"], i["from"], i["to"]), ("2612", "a", "b"))
        self.assertEqual(i["airports"][0], {"ident": "ADK", "icao": "PADK", "name": "ADAK", "city": "ADAK ISLAND", "state": "AK", "military": False,
                                            "charts": [{"code": "IAP", "name": "RNAV (GPS) RWY 23 & 5", "pdf": "1.PDF"}]})
        self.assertEqual((i["airports"][1]["military"], i["airports"][1]["charts"]), (True, []))


class AirportMaps(unittest.TestCase):
    def test_features_become_airports(self):
        ring = [[-74.0, 40.0], [-74.0, 40.0000014], [-73.9, 40.1], [-74.0, 40.0]]
        poly = {"type": "Polygon", "coordinates": [ring]}
        f = lambda p, g=poly: {"properties": {"FAA_ID": "JFK", "ICAO_ID": None, **p}, "geometry": g}
        empty = {n: (1, {}, []) for n in [*taxi_build.SURFACES, *taxi_build.POINTS]}
        out = taxi_build.convert({**empty,
            "AM_Runway": (1, {"SURFACE": {"1": "Concrete"}, "RWY_OPER": {"O": "Open"}}, [f({"RWY_ID": " 04L/22R ", "SURFACE": 1, "RWY_OPER": "O", "ICAO_ID": "KJFK"}), f({"FAA_ID": None}), f({}, None)]),
            "AM_Hotspot": (1, {}, [f({"HOT_ID": "HS1", "CS_TEXT": "Hold short"}, {"type": "MultiPolygon", "coordinates": [[ring], [ring]]}), f({"FAA_ID": "XXX", "HOT_ID": "HS9"})]),
            "AM_Stopway": (1, {"STP_TYPE": {"2": "Blast pad"}}, [f({"STP_TYPE": 2, "RWY_END": "04L"})]),
            "AM_Wind_Indicator": (1, {}, [f({"WIND_TYPE": None, "LIGHTING": "Yes"}, {"type": "Point", "coordinates": [-75, 41]})])})
        self.assertEqual(list(out), ["JFK"])                                            # XXX has no runway or taxiway
        a, flat = out["JFK"], [40.0, -74.0, 40.000001, -74.0, 40.1, -73.9, 40.0, -74.0]
        self.assertEqual((a["icao"], a["bbox"]), ("KJFK", [40.0, -75, 41, -73.9]))
        self.assertEqual(a["rwy"], [{"d": "04L/22R", "o": "Open", "s": "Concrete", "p": [flat]}])
        self.assertEqual(a["hot"], [{"d": "HS1", "o": "", "t": "Hold short", "p": [flat, flat]}])
        self.assertEqual(a["stp"], [{"d": "Blast pad", "o": "", "t": "04L", "p": [flat]}])
        self.assertEqual(a["pts"], [{"k": "wnd", "d": "Wind indicator (lit)", "la": 41, "lo": -75}])


class Numbers(unittest.TestCase):
    def test_num(self):
        self.assertEqual(nasr_build.num("5"), 5); self.assertEqual(nasr_build.num("5.0"), 5)
        self.assertEqual(nasr_build.num("5.25"), 5.25); self.assertIsNone(nasr_build.num("")); self.assertIsNone(nasr_build.num("x"))
        self.assertIsNone(nasr_build.num(None))

    def test_clean_drops_empties(self):
        self.assertEqual(nasr_build.clean({"a": 1, "b": "", "c": None, "d": [], "e": 0}), {"a": 1, "e": 0})


class Cifp(unittest.TestCase):
    def test_coordinates(self):
        self.assertEqual(cifp_build.coord("N42283012", "W071172850"), (42.47503, -71.29125))
        self.assertEqual(cifp_build.coord("S33510000", "E151120000"), (-33.85, 151.2))
        self.assertIsNone(cifp_build.coord("garbage!!", "W07117285"))

    def test_altitudes(self):
        self.assertEqual(cifp_build.alt("02500"), 2500); self.assertEqual(cifp_build.alt("FL180"), 18000)
        self.assertIsNone(cifp_build.alt("")); self.assertIsNone(cifp_build.alt("ABC"))

    def test_approach_names_match_what_the_app_matches_against(self):
        n = cifp_build.approach_name
        self.assertEqual(n("I11"), "ILS RWY 11"); self.assertEqual(n("I28L"), "ILS RWY 28L")
        self.assertEqual(n("R15"), "RNAV (GPS) RWY 15"); self.assertEqual(n("R10Y"), "RNAV (GPS) Y RWY 10")
        self.assertEqual(n("L19"), "LOC RWY 19"); self.assertEqual(n("B19"), "LOC BC RWY 19")
        self.assertEqual(n("V15"), "VOR RWY 15"); self.assertEqual(n("D33"), "VOR/DME RWY 33")
        self.assertEqual(n("V-A"), "VOR-A")


class Airspace(unittest.TestCase):
    def test_simplify_keeps_corners_and_closed_ring(self):
        ring = [(0, 0)] + [(i / 100, 0) for i in range(1, 100)] + [(1, 0)] + [(1, i / 100) for i in range(1, 100)] + [(1, 1), (0, 1), (0, 0)]
        s = aero_build.simplify(ring, 0.001)
        self.assertEqual(s[0], s[-1]); self.assertLess(len(s), 12)
        for corner in [(1, 0), (1, 1), (0, 1)]:
            self.assertIn(corner, s)

    def test_small_rings_untouched(self):
        sq = [(0, 0), (1, 0), (1, 1), (0, 0)]
        self.assertEqual(aero_build.simplify(sq, 0.5), sq)


def diagram(ends_by_runway, rot_deg=0.0, scale=0.03, size=(612, 792)):
    """A synthetic airport diagram: each runway a long thin filled black bar, drawn north-up (or rotated)."""
    lat0 = sum(e[1] for r in ends_by_runway for e in r) / sum(len(r) for r in ends_by_runway)
    lon0 = sum(e[2] for r in ends_by_runway for e in r) / sum(len(r) for r in ends_by_runway)
    to_xy, _ = apd_georef.local(lat0, lon0)
    doc = pymupdf.open(); page = doc.new_page(width=size[0], height=size[1])
    cx, cy = size[0] / 2, size[1] / 2
    c, s = math.cos(math.radians(rot_deg)), math.sin(math.radians(rot_deg))

    def pt(e):
        x, y = to_xy(e[1], e[2])
        x, y = x * scale, y * scale
        return pymupdf.Point(cx + x * c - y * s, cy - (x * s + y * c))
    for r in ends_by_runway:
        a, b = pt(r[0]), pt(r[1])
        d = b - a; L = math.hypot(d.x, d.y)
        nx, ny = -d.y / L * 1.6, d.x / L * 1.6
        shape = page.new_shape()
        shape.draw_polyline([pymupdf.Point(a.x + nx, a.y + ny), pymupdf.Point(b.x + nx, b.y + ny),
                             pymupdf.Point(b.x - nx, b.y - ny), pymupdf.Point(a.x - nx, a.y - ny)])
        shape.finish(fill=(0, 0, 0), color=None, closePath=True)
        shape.commit()
    return doc.tobytes(), pt


class Georeference(unittest.TestCase):
    # Two crossing runways near Albany-ish, ends (id, lat, lon, heading).
    RW = {"1/19": {"ends": [["1", 42.7380, -73.8100, 10], ["19", 42.7600, -73.7960, 190]]},
          "10/28": {"ends": [["10", 42.7520, -73.8250, 100], ["28", 42.7470, -73.7900, 280]]}}

    def check(self, rec, rw):
        pts = rec["p"]
        # Recover lat/lon of the two page corners from the control points and verify the runway ends fall where the bars were drawn.
        x = [p[0] for p in pts]; y = [p[1] for p in pts]
        self.assertEqual(len(pts), 4)
        self.assertEqual(len({(p[2], p[3]) for p in pts}), 4)
        # opposite corners are on opposite sides of the airport
        lats = [p[2] for p in pts]
        self.assertLess(min(lats), 42.74); self.assertGreater(max(lats), 42.76)

    def test_two_runways_register(self):
        data, pt = diagram([r["ends"] for r in self.RW.values()])
        rec = apd_georef.register(data, self.RW)
        self.assertIsNotNone(rec)
        self.check(rec, self.RW)
        # Georeference quality: control points are (pageX, pageY[y up], lat, lon). Fit page -> geo, then every runway end
        # must project onto the exact spot where its bar end was drawn (within 3 points = ~90 m at this scale).
        import numpy as np
        P = np.array([[p[0], p[1]] for p in rec["p"]]); G = np.array([[p[3], p[2]] for p in rec["p"]])   # (x,y) -> (lon,lat)
        A = np.c_[P, np.ones(4)]
        coef, *_ = np.linalg.lstsq(A, G, rcond=None)
        M, off = coef[:2].T, coef[2]
        for r in self.RW.values():
            for e in r["ends"]:
                xy = np.linalg.solve(M, np.array([e[2], e[1]]) - off)         # page point (y up) for this lat/lon
                drawn = pt(e)                                                   # where the bar end was drawn (y down)
                self.assertAlmostEqual(xy[0], drawn.x, delta=3)
                self.assertAlmostEqual(792 - xy[1], drawn.y, delta=3)

    def test_no_runways_or_empty_page_gives_nothing(self):
        doc = pymupdf.open(); doc.new_page()
        self.assertIsNone(apd_georef.register(doc.tobytes(), self.RW))
        self.assertIsNone(apd_georef.register(doc.tobytes(), {}))

    def test_rotated_page_is_refused(self):
        doc = pymupdf.open(); p = doc.new_page(); p.set_rotation(90)
        self.assertIsNone(apd_georef.register(doc.tobytes(), self.RW))

    def test_similarity_recovers_scale_and_rotation(self):
        import numpy as np
        Z = [0j, 100 + 0j, 100 + 50j]
        a0, b0 = 0.02 * complex(math.cos(0.3), math.sin(0.3)), 5 + 7j
        W = [a0 * z + b0 for z in Z]
        a, b = apd_georef.similarity(Z, W)
        self.assertAlmostEqual(abs(a), 0.02, places=9); self.assertAlmostEqual(abs(b - b0), 0, places=6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
