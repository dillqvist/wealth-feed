import datetime as dt
import json
import os
import tempfile
import unittest

import build_feed as bf

D = dt.date


def person(**kw):
    p = {"id": "a", "name": "A", "source": "S", "anchorNetWorth": 100_000_000_000,
         "anchorDate": "2026-10-01", "ticker": "TSLA", "tickerShare": 0.5,
         "yearAgoNetWorth": None, "reference": "https://example.com"}
    p.update(kw)
    return p


ROWS = [(D(2025, 11, 12), 50.0), (D(2026, 9, 30), 100.0), (D(2026, 10, 1), 100.0),
        (D(2026, 11, 11), 120.0), (D(2026, 11, 12), 120.0)]
TODAY = D(2026, 11, 20)


def build(people, fn):
    return bf.build(people, fn, today=TODAY, warn=lambda m: None)


class FormulaTests(unittest.TestCase):
    def test_formula(self):
        out = build([person()], lambda t: ROWS)
        # 100e9 * (1 + 0.5 * 0.2) = 110e9
        self.assertEqual(out["people"][0]["netWorth"], 110_000_000_000)
        self.assertEqual(out["asOf"], "2026-11-12")

    def test_base_is_close_on_or_before_anchor(self):
        rows = [(D(2026, 9, 29), 80.0), (D(2026, 10, 3), 999.0), (D(2026, 11, 12), 160.0)]
        out = build([person(anchorDate="2026-10-02")], lambda t: rows)
        self.assertEqual(out["people"][0]["netWorth"], 150_000_000_000)  # 1+.5*(160/80-1)

    def test_per_second_from_year_ago_networth(self):
        p = person(yearAgoNetWorth=50_000_000_000)
        out = build([p], lambda t: ROWS)
        secs = (D(2026, 11, 12) - D(2025, 10, 1)).days * 86400
        self.assertAlmostEqual(out["people"][0]["perSecond"], 60e9 / secs, places=1)

    def test_per_second_from_ticker_move(self):
        out = build([person()], lambda t: ROWS)
        # price 50 -> 120 over the year: +140%; 0.5 * 1.4 * 110e9 / secs
        secs = (D(2026, 11, 12) - D(2025, 11, 12)).days * 86400
        self.assertAlmostEqual(out["people"][0]["perSecond"], 0.5 * 1.4 * 110e9 / secs, places=1)

    def test_negative_per_second(self):
        out = build([person(yearAgoNetWorth=200_000_000_000)], lambda t: ROWS)
        self.assertLess(out["people"][0]["perSecond"], 0)


class FallbackTests(unittest.TestCase):
    def test_no_ticker(self):
        out = build([person(ticker=None, tickerShare=None)], lambda t: self.fail("called"))
        self.assertEqual(out["people"][0]["netWorth"], 100_000_000_000)
        self.assertEqual(out["people"][0]["perSecond"], 0)
        # No prices: the figures are as of their anchor date, not the day the job ran.
        self.assertEqual(out["asOf"], "2026-10-01")

    def test_failed_fetch_keeps_anchor_and_warns(self):
        warnings = []

        def fn(t):
            if t == "BAD":
                raise OSError("boom")
            return ROWS
        people = [person(id="a"), person(id="b", ticker="BAD")]
        out = bf.build(people, fn, today=TODAY, warn=warnings.append)
        by = {p["id"]: p for p in out["people"]}
        self.assertEqual(by["b"]["netWorth"], 100_000_000_000)
        self.assertEqual(by["a"]["netWorth"], 110_000_000_000)
        self.assertEqual(len(warnings), 1)

    def test_offline(self):
        out = build([person()], None)
        self.assertEqual(out["people"][0]["netWorth"], 100_000_000_000)

    def test_offline_date_is_newest_anchor(self):
        out = build([person(id="a", anchorDate="2026-01-15"), person(id="b", anchorDate="2026-11-01")], None)
        self.assertEqual(out["asOf"], "2026-11-01")

    def test_date_never_after_today(self):
        out = build([person(anchorDate="2027-01-01")], None)
        self.assertEqual(out["asOf"], TODAY.isoformat())

    def test_ranking(self):
        people = [person(id="x", anchorNetWorth=10, ticker=None, tickerShare=None),
                  person(id="y", anchorNetWorth=30, ticker=None, tickerShare=None),
                  person(id="z", anchorNetWorth=20, ticker=None, tickerShare=None)]
        out = build(people, None)
        self.assertEqual([(p["id"], p["rank"]) for p in out["people"]],
                         [("y", 1), ("z", 2), ("x", 3)])


class InvalidInputTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.out = os.path.join(self.dir.name, "wealth.json")
        with open(self.out, "w") as f:
            f.write("PREVIOUS")

    def run_main(self, content):
        path = os.path.join(self.dir.name, "people.json")
        if content is not None:
            with open(path, "w") as f:
                f.write(content)
        return bf.main(["--people", path, "--out", self.out, "--offline"])

    def test_invalid_inputs_do_not_overwrite(self):
        cases = [None, "not json", "{}", '{"people": []}',
                 json.dumps({"people": [{"id": "a"}]}),
                 json.dumps({"people": [person(anchorNetWorth="x")]})]
        for c in cases:
            with self.subTest(c=c):
                self.assertNotEqual(self.run_main(c), 0)
                with open(self.out) as f:
                    self.assertEqual(f.read(), "PREVIOUS")

    def test_valid_offline_run_writes_file(self):
        doc = {"compiled": "2026-11-12", "people": [person()]}
        self.assertEqual(self.run_main(json.dumps(doc)), 0)
        with open(self.out) as f:
            data = json.load(f)
        self.assertEqual(data["people"][0]["rank"], 1)


if __name__ == "__main__":
    unittest.main()
