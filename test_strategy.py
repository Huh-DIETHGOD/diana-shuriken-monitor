"""Deterministic, offline checks. Quantities are fictional examples."""
import unittest
from copy import deepcopy

import strategy as s


def mayor(year, name="Marina", perks=(), deputy=None):
    m = {"name": name, "perks": [{"name": p} for p in perks], "election": {"year": year}}
    if deputy:
        m["minister"] = {"name": "Diana", "perk": {"name": deputy, "minister": True}}
    return {"mayor": m}


def candidate(name, votes, ritual=False, star=False):
    return {"name": name, "votes": votes,
            "perks": [{"name": s.RITUAL, "minister": star}] if ritual else []}


def book(bid=79500, ask=89500.1, amount=500):
    return {"sell_summary": [{"pricePerUnit": bid, "amount": amount}],
            "buy_summary": [{"pricePerUnit": ask, "amount": 1000}]}


def rotation():
    # The fourth of six 6-hour slots in SkyBlock year 521.
    names = ["Marina", "Aatrox", "Cole", "Diana", "Foxy", "Paul"]
    return "|year=521\n" + "".join(f"|mayor{i}={n}\n" for i, n in enumerate(names, 1))


class ElectionTests(unittest.TestCase):
    def test_calendar_and_active_perks(self):
        self.assertEqual(s.fmt(s.start(530)), "2026-12-11 15:15")
        self.assertEqual(s.fmt(s.start(531)), "2026-12-16 19:15")
        self.assertEqual(s.active(mayor(528, "Diana", [s.RITUAL])["mayor"]), "市长")
        self.assertEqual(s.active(mayor(530, deputy=s.RITUAL)["mayor"]), "部长")
        self.assertIsNone(s.active(mayor(527, "Diaz", deputy="Huntress' Intuition")["mayor"]))
        self.assertIsNone(s.active(mayor(503, "Diana", ["Sharing is Caring"])["mayor"]))

    def test_minister_requires_starred_ritual_and_clear_lead(self):
        # Selected fields from the year 530 election, deliberately unordered.
        rows = [candidate("Aatrox", 271583), candidate("Marina", 686130),
                candidate("Diana", 475602, True, True), candidate("Paul", 179346)]
        poll = {"year": 530, "candidates": rows}
        self.assertEqual(s.likely(poll), "部长")
        rows[2]["perks"][0]["minister"] = False
        self.assertIsNone(s.likely(poll))
        rows[2]["votes"] = 900000
        self.assertEqual(s.likely(poll), "市长")
        rows[2]["votes"] = 700000
        self.assertIsNone(s.likely(poll))
        rows[2] = candidate("Diana", 475602, True, True)
        rows[1] = candidate("Jerry", 800000)
        self.assertIsNone(s.likely(poll))
        self.assertIsNone(s.likely({"candidates": [candidate("Diana", 199, True),
                                                 candidate("Paul", 90), candidate("Foxy", 80)]}))

    def test_rotations_match_year_and_skip_cancelled_slots(self):
        raw = rotation()
        first = s.start(520)
        expected = [(first+h*s.H, first+(h+6)*s.H) for h in (18, 54, 90)]
        self.assertEqual(s.jerry_windows(520, raw), expected)
        self.assertEqual(s.jerry_windows(520, raw+"|strike=3-5,16"), expected[1:2])
        self.assertEqual(s.jerry_windows(519, raw), [])
        self.assertEqual(s.jerry_windows(520, raw.replace("Foxy", "Diana")), [])
        self.assertEqual(s.jerry_windows(520, raw+"|strike=unknown"), [])


class MarketTests(unittest.TestCase):
    def test_depth_and_weighted_partial_last_level(self):
        product = book(990, 1104, 100)
        product["sell_summary"] += [{"pricePerUnit": 1000, "amount": 20},
                                    {"pricePerUnit": 989, "amount": 500}]
        product["buy_summary"] += [{"pricePerUnit": 1100, "amount": 10},
                                   {"pricePerUnit": 1106, "amount": 200}]
        q = s.quote(product, 50)
        self.assertEqual((q["bid"], q["ask"], q["top"]), (1000, 1100, 20))
        self.assertEqual((q["depth"], q["wall"]), (120, 1010))
        self.assertAlmostEqual(q["avg"], (20*1000 + 30*990)/50)
        self.assertIsNone(s.quote(product, 621)["avg"])

    def test_invalid_prices_and_crossed_book(self):
        for product in (book(100, 99), book(0), book(float("nan")),
                        book(ask=float("inf")), book(amount=0)):
            with self.subTest(product=product), self.assertRaises(ValueError):
                s.quote(product, 1)

    def test_tax_and_pre_election_baseline(self):
        self.assertEqual(s.money(80000, .0125, 70000), "+9.00M")
        self.assertEqual(s.money(80000, .05, 77000), "-1.00M")
        t = s.start(530)
        hist = [(t-h*s.H, 50000, 60000+h) for h in (168, 140, 130, 120, 100, 94)]
        hist.extend([(t-169*s.H, 50000, 95000), (t-93*s.H, 50000, 99000)])
        cfg = {"fallback_rebuy": 70000}
        self.assertEqual(s.baseline(cfg, hist, t)[0], 60125)
        self.assertEqual(s.baseline(cfg, hist[1:], t)[0], 70000)


class SignalTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(position_units=0, rotation_pct=25, batch_size=250,
                        tax_pct=1.25, min_gap=8000, fallback_rebuy=70000, sales={})
        self.state = {"cycles": {}, "sent": {}, "history": []}
        self.live = mayor(530, "Marina", ["Fishing Festival"], s.RITUAL)
        self.closed = mayor(531, "Cole")

    def evaluate(self, poll, hours, product=None, windows=None):
        year = poll["mayor"]["election"]["year"]
        now = s.start(year)+hours*s.H
        q = s.quote(product or book(), self.cfg["batch_size"])
        q["time"] = now
        return s.evaluate(self.cfg, self.state, poll, q, now, windows)

    def mark_sent(self, signal, expected):
        self.assertIsNotNone(signal)
        self.assertEqual(signal[0], expected)
        self.state["sent"][signal[0]] = True

    def test_clock_guard(self):
        for h in (-1, 124):
            with self.assertRaises(ValueError):
                self.evaluate(self.live, h)

    def test_sale_tax_retries_and_deduplication(self):
        committed = deepcopy(self.state)
        first = self.evaluate(self.live, 52)
        self.assertIn("+18.38M", first[2])
        self.assertIn("80,381", first[2])
        # monitor.run commits only after a successful delivery.
        self.state = committed
        self.assertEqual(first, self.evaluate(self.live, 52))
        self.mark_sent(first, "530-sell")
        self.assertIsNone(self.evaluate(self.live, 54))
        self.mark_sent(self.evaluate(self.live, 60, book(90000, 101000)), "530-rise")
        self.assertIsNone(self.evaluate(self.live, 62, book(90000, 103000)))
        self.mark_sent(self.evaluate(self.live, 76, book(73000, 76500)), "530-risk")
        self.mark_sent(self.evaluate(self.live, 100), "530-tail")
        self.assertIsNone(self.evaluate(self.live, 116))

    def test_insufficient_depth_margin_or_remaining_allocation(self):
        self.assertIsNone(self.evaluate(self.live, 51, book(amount=12)))
        self.assertIsNone(self.evaluate(self.live, 52, book(72000, 78000)))
        self.cfg["position_units"] = 1000
        self.cfg["sales"]["530"] = {"price": 88000, "quantity": 250}
        self.assertIsNone(self.evaluate(self.live, 54))
        self.cfg["sales"]["530"]["quantity"] = 240
        self.assertIn("挂 10 枚", self.evaluate(self.live, 56)[2])

    def test_pre_election_reversal_and_failed_ritual(self):
        prev = mayor(529, "Finnegan")
        rows = [candidate("Marina", 50000), candidate("Diana", 35000, True, True),
                candidate("Paul", 25000)]
        prev["current"] = {"year": 530, "candidates": rows}
        self.assertIsNone(self.evaluate(prev, 55))
        self.mark_sent(self.evaluate(prev, 55, book(64000, 68000)), "530-pre")
        rows[1]["votes"] = 10000
        self.mark_sent(self.evaluate(prev, 61), "530-reverse")
        self.assertIsNone(self.evaluate(prev, 64))
        self.mark_sent(self.evaluate(mayor(530), 2), "530-cancel")

    def test_continuous_ritual_suppresses_intermediate_tail_and_rebuy(self):
        self.live["current"] = {"year": 531, "candidates": [
            candidate("Diana", 90000, True), candidate("Cole", 50000), candidate("Paul", 32000)]}
        self.mark_sent(self.evaluate(self.live, 52), "530-sell")
        self.assertIsNone(self.evaluate(self.live, 110))
        successor = mayor(531, "Diana", [s.RITUAL])
        self.assertIsNone(self.evaluate(successor, 17))
        self.assertTrue(self.state["cycles"]["531"]["continued"])
        self.mark_sent(self.evaluate(successor, 103), "531-tail")

    def test_rebuy_uses_actual_price_and_quad_tax(self):
        self.cfg["sales"]["530"] = {"price": 80000, "quantity": 50}
        derpy = mayor(531, "Derpy", ["QUAD TAXES!!!"])
        self.assertIsNone(self.evaluate(derpy, 12, book(65000, 69000)))
        signal = self.evaluate(derpy, 22, book(65000, 68000))
        self.mark_sent(signal, "530-rebuy")
        self.assertIn("录入卖价", signal[2])
        self.assertIn("5% 卖出税", signal[2])
        self.assertIn("+8.00M", signal[2])
        self.assertIsNone(self.evaluate(derpy, 24, book(60000, 65500)))

    def test_hypothetical_rebuy_and_no_chase(self):
        self.mark_sent(self.evaluate(self.live, 51), "530-sell")
        cheap = book(60000, 68000)
        self.assertIsNone(self.evaluate(self.closed, 5, cheap))
        signal = self.evaluate(self.closed, 12, cheap)
        self.assertIn("未确认成交", signal[2])
        self.assertIn("节后可接回", signal[1])
        # Simulate a check without successful delivery at the earlier opportunity.
        later = self.evaluate(self.closed, 52)
        self.assertIn("暂缓接回", later[1])
        self.mark_sent(later, "530-wait")
        self.assertIsNone(self.evaluate(self.closed, 54))
        self.mark_sent(self.evaluate(self.closed, 56, cheap), "530-rebuy")
        self.assertIsNone(self.evaluate(self.closed, 58, cheap))
        self.assertIsNone(self.evaluate(self.closed, 72, cheap))

    def test_short_window_stricter_edge_and_distinct_keys(self):
        jerry = mayor(520, "Jerry", ["Perkpocalypse"])
        windows = s.jerry_windows(520, rotation())
        self.assertIsNone(self.evaluate(jerry, 16, windows=windows))
        self.assertIsNone(self.evaluate(jerry, 18, book(78000), windows))
        self.mark_sent(self.evaluate(jerry, 18, windows=windows), "520-J18-short")
        self.assertIsNone(self.evaluate(jerry, 19, windows=windows))
        self.assertIsNone(self.evaluate(jerry, 24, windows=windows))
        self.mark_sent(self.evaluate(jerry, 55, windows=windows), "520-J54-short")


if __name__ == "__main__":
    unittest.main()
