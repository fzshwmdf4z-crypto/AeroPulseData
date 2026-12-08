#!/usr/bin/env python3
"""Tests for the approach-plate minimums parser (tools/iap_mins.py) on synthetic plates laid out like the FAA's.

Run: pip install pymupdf && python3 tests/test_iap_mins.py
"""
import os, sys, datetime, unittest, warnings
warnings.filterwarnings("ignore")
import pymupdf

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import iap_mins


def plate(rows, x0=100, y0=300):
    """A one-page PDF with a CATEGORY header and the given table rows (each a list of (dx, text))."""
    doc = pymupdf.open()
    p = doc.new_page(width=387, height=593)
    p.insert_text((x0, y0), "CATEGORY", fontsize=6)
    for dx, t in [(60, "A"), (80, "B"), (100, "C"), (120, "D")]:
        p.insert_text((x0 + dx, y0), t, fontsize=6)
    y = y0 + 14
    for row in rows:
        for dx, t in row:
            p.insert_text((x0 + dx, y), t, fontsize=6)
        y += 10
    return doc[0]


class Parser(unittest.TestCase):
    def test_ils_row(self):
        p = plate([[(-90, "S-ILS"), (-60, "1"), (0, "484/18"), (50, "200"), (80, "(200-1/2)")],
                   [(-90, "S-LOC"), (-60, "1"), (0, "720/24"), (50, "436"), (80, "(500-1)")],
                   [(-90, "CIRCLING"), (0, "820-1"), (50, "535")]])
        self.assertEqual(iap_mins.minimums(p), [["S-ILS", 484], ["S-LOC", 720]])

    def test_rnav_rows_with_lnav_vnav_split_over_three_lines(self):
        p = plate([[(-90, "LPV"), (-60, "DA"), (0, "667-"), (30, "3/4"), (60, "250")],
                   [(-90, "LNAV/")],
                   [(-90, "DA"), (0, "894-1"), (60, "477")],
                   [(-90, "VNAV")],
                   [(-90, "LNAV"), (-60, "MDA"), (0, "880-"), (30, "3/4"), (60, "463")]])
        self.assertEqual(iap_mins.minimums(p), [["LPV", 667], ["LNAV/VNAV", 894], ["LNAV", 880]])

    def test_altitude_on_the_following_line(self):
        # Plates where a fraction forces the altitude onto the next text row.
        p = plate([[(-90, "LPV"), (-60, "DA"), (0, "34")],
                   [(0, "667-"), (30, "34"), (60, "250")]])
        self.assertEqual(iap_mins.minimums(p), [["LPV", 667]])

    def test_circling_only_and_no_table(self):
        self.assertEqual(iap_mins.minimums(plate([[(-90, "CIRCLING"), (0, "1200-1"), (50, "700")]])), [])
        doc = pymupdf.open(); p = doc.new_page(); p.insert_text((50, 50), "Nothing here", fontsize=8)
        self.assertEqual(iap_mins.minimums(p), [])
        self.assertEqual(iap_mins.minimums(pymupdf.open().new_page()), [])

    def test_conventional_straight_in(self):
        p = plate([[(-90, "S-33"), (0, "840-1"), (50, "400")]])
        self.assertEqual(iap_mins.minimums(p), [["S-33", 840]])

    def test_duplicates_collapse_and_implausible_values_dropped(self):
        p = plate([[(-90, "LNAV"), (0, "880-1")], [(-90, "LNAV"), (0, "880-1")], [(-90, "LP"), (0, "99999")]])
        self.assertEqual(iap_mins.minimums(p), [["LNAV", 880]])


class Cycles(unittest.TestCase):
    def test_current_cycle_matches_the_faa_calendar(self):
        d = datetime.date
        self.assertEqual(iap_mins.current_cycle(d(2026, 1, 22)), "2601")
        self.assertEqual(iap_mins.current_cycle(d(2026, 2, 18)), "2601")
        self.assertEqual(iap_mins.current_cycle(d(2026, 2, 19)), "2602")
        self.assertEqual(iap_mins.current_cycle(d(2026, 12, 7)), "2612")      # current as of the day this was written
        self.assertEqual(iap_mins.current_cycle(d(2026, 12, 31)), "2613")


class Packing(unittest.TestCase):
    def test_pack_round_trips_as_raw_deflate(self):
        import zlib, json
        blob, n = iap_mins.pack({"SYR": [["RNAV (GPS) RWY 15", [["LPV", 667]]]]})
        self.assertEqual(json.loads(zlib.decompress(blob, -15)), {"SYR": [["RNAV (GPS) RWY 15", [["LPV", 667]]]]})
        self.assertGreater(n, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
