"""Offline checks of a real monitor run with synthetic data and no external I/O."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import monitor
import strategy as st


class MonitorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.now = st.start(530) + 60*st.H
        self.cfg = monitor.check_config(monitor.load_json(Path(__file__).with_name("config.example.json")))
        self.cfg["notify"] = {"kind": "serverchan", "sendkey": "SCTmock"}
        self.election = {"success": True, "lastUpdated": self.now*1000, "mayor": {
            "election": {"year": 530}, "name":"Marina",
            "minister": {"name": "Diana", "perk":{"name": st.RITUAL}}}}
        self.book = {"success": True, "lastUpdated": self.now*1000, "products": {
            st.PRODUCT: {"sell_summary":[{"pricePerUnit": 82000, "amount": 1000}],
                         "buy_summary":[{"pricePerUnit": 89000, "amount": 600}]}}}
        fixtures = {monitor.BAZAAR:self.book, monitor.ELECTION:self.election, monitor.SKYBZ:None,
                    monitor.COFL:None}
        get = patch("monitor.get", side_effect=lambda url, **kw: fixtures.get(url))
        get.start()
        self.addCleanup(get.stop)
        send = patch("monitor.notify.send")
        self.send = send.start()
        self.addCleanup(send.stop)

    def check(self, preview=False):
        with contextlib.redirect_stdout(io.StringIO()) as capture:
            monitor.run(self.cfg, self.data, self.now, preview)
        return capture.getvalue()

    def test_preview_is_read_only(self):
        self.assertIn("挂卖", self.check(True))
        self.send.assert_not_called()
        self.assertFalse(list(self.data.iterdir()))

    def switch(self, y, name="Diana", minutes=2, perks=()):
        self.now = st.start(y) + minutes*60
        self.election["lastUpdated"] = self.book["lastUpdated"] = self.now * 1000
        self.election["mayor"] = {"election":{"year": y}, "name": name,
                                  "perks":[{"name":perk} for perk in perks]}

    def test_install_midterm_and_during_cutover_is_silent(self):
        self.switch(530)
        self.check()
        self.switch(530, minutes=47*60, perks=[st.RITUAL])
        self.check()
        self.send.assert_not_called()

    def test_mayor_only_across_multiple_elections(self):
        self.check()  # The minister has the Ritual perk.
        self.switch(531, "Marina")
        self.election["mayor"]["minister"] = {"name":"Diana","perk":{"name":st.RITUAL}}
        self.check()
        self.switch(532, "Jerry", perks=["Perkpocalypse"])
        self.check()
        self.switch(533, "Cole")
        self.election["current"] = {"year":534,"candidates":[
            {"name":"Diana","votes":110000,"perks":[{"name":st.RITUAL}]},
            {"name":"Cole","votes":20000},{"name":"Marina","votes":4000}]}
        self.check()
        self.send.assert_not_called()
        self.switch(534)
        self.check(True)
        self.send.assert_not_called()
        self.check()
        self.assertIn("未携带神话节特权", self.send.call_args.args[2])
        self.assertIn("534", self.send.call_args.args[1])
        for minute in [2,5,10,20,25,60,60*100]:
            self.switch(534, minutes=minute)
            self.check()
        self.send.assert_called_once()
        self.switch(535, perks=[st.RITUAL])
        self.check()
        self.assertIn("神话节特权已开启", self.send.call_args.args[2])
        self.assertIn("535", self.send.call_args.args[1])
        self.assertEqual(self.send.call_count, 2)
        for f in self.data.iterdir():
            self.assertNotIn("SCTmock", f.read_text())

    def test_ambiguous_outbound_failure_never_retries(self):
        self.check()
        self.switch(531)
        self.send.side_effect = RuntimeError("连接超时")
        with self.assertRaises(RuntimeError):
            self.check()
        self.send.side_effect = None
        self.switch(531, minutes=5)
        self.check()
        self.send.assert_called_once()
        state = monitor.load_json(self.data/"state.json")
        self.assertIn("未确认受理", state["last_push"])

    def test_timer_probes_cover_all_six_possible_hours(self):
        timer = (Path(__file__).parent/"systemd"/"diana-shuriken.timer").read_text()
        self.assertIn("03,07,11,15,19,23:17,20,35,40:00 UTC",timer)
        for year in range(530, 542):
            when = st.start(year)
            self.assertIn(when%86400//3600, (3,7,11,15,19,23))
            self.assertEqual(when%3600, 15*60)
            self.assertEqual(st.start(year+1)-when,124*st.H)
            for offset in (2,5,10,20,25):
                self.assertTrue(monitor.in_window(when+offset*60))
            self.assertFalse(monitor.in_window(when+30*60))
            self.assertFalse(monitor.in_window(when-1))

    def test_stale_result_can_be_rechecked_but_never_sent_late(self):
        self.check()
        self.switch(531)
        self.election["lastUpdated"] = (st.start(531)-1)*1000
        with self.assertRaises(ValueError):
            self.check()
        self.send.assert_not_called()
        self.switch(531, minutes=10)
        self.check()
        self.send.assert_called_once()
        self.switch(532, minutes=30)
        self.check()
        self.switch(533, minutes=720)
        self.check()
        self.send.assert_called_once()

    def test_log_only_and_enabling_during_term(self):
        self.cfg["notify"] = {"kind":"log"}
        self.check()
        self.switch(531)
        self.check()
        self.cfg["notify"] = {"kind":"serverchan","sendkey":"SCTmock"}
        self.switch(531, minutes=10)
        self.check()
        self.send.assert_not_called()

    def test_market_failure_cannot_block_or_repeat_election_result(self):
        self.check()
        self.switch(531)
        self.book["lastUpdated"] -= 7200*1000
        with self.assertRaises(ValueError):
            self.check()
        self.assertIn("行情暂不可用", self.send.call_args.args[2])
        self.switch(531, minutes=5)
        self.check()
        self.send.assert_called_once()

    def test_market_signals_are_local_only(self):
        self.switch(530, minutes=60, perks=[st.RITUAL])
        self.assertIn("挂卖", self.check())
        self.switch(530, minutes=100*60, perks=[st.RITUAL])
        self.assertIn("尾段复核", self.check())
        self.switch(531, "Marina", minutes=15*60)
        self.book["products"][st.PRODUCT]["buy_summary"][0]["pricePerUnit"] = 68000
        self.book["products"][st.PRODUCT]["sell_summary"][0]["pricePerUnit"] = 64000
        self.assertIn("接回", self.check())
        self.send.assert_not_called()

    def test_setup_hidden_input_and_atomic_permissions(self):
        path = self.data / "config.json"
        monitor.atomic(path, self.cfg)
        with patch("monitor.CONFIG", path), patch("monitor.os.geteuid",return_value=0), \
                patch("monitor.getpass.getpass", return_value="SCTmockSetup"), \
                patch("monitor.sys.stdin.isatty",return_value=True), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            monitor.setup(self.cfg)
        self.assertNotIn("SCTmockSetup", out.getvalue())
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.assertEqual(monitor.load_json(path)["notify"]["sendkey"],"SCTmockSetup")
        self.send.assert_not_called()

    def test_validate_config(self):
        for bad in ({"rotation_pct":130},{"tax_pct":-1},{"sales":{"530":{"quantity":0}}},
                    {"batch_size":0},{"fallback_rebuy":float("inf")}):
            with self.assertRaises(ValueError):
                monitor.check_config(dict(self.cfg, **bad))

    def test_weighted_execution(self):
        self.cfg["sales"] = {"530":{"quantity":400, "price":80000},
                             "531":{"quantity":100, "price":90000}}
        state = monitor.new_state()
        state["cycles"]["531"] = {"continued":True}
        self.assertEqual(st.filled(self.cfg, state, 531), {"price":82000,"quantity":500})

    def test_after_rebuy_next_election_can_trigger(self):
        self.election["mayor"] = {"election":{"year":530},"name":"Marina"}
        self.election["current"] = {"year":531,"candidates":[
            {"name":"Diana","votes":110000,"perks":[{"name":st.RITUAL}]},
            {"name":"Cole","votes":20000},{"name":"Marina","votes":4000}]}
        state = monitor.new_state()
        state["sent"]["529-rebuy"] = self.now - st.H
        state["cycles"]["529"] = {"active":True, "sell":99000}
        q = dict(time=self.now,bid=63000,ask=66000,n=250,avg=63000,top=100,depth=1000,wall=300)
        self.assertEqual(st.evaluate(self.cfg,state,self.election,q,self.now)[0],"531-pre")

    def test_history_rejects_corrupt_rows(self):
        when = monitor.datetime.fromtimestamp(self.now, monitor.timezone.utc).isoformat()
        sample = dict(timestamp=when, sell=76000, buy=85000)
        rows = [None, {},dict(sample,buy=300),sample]
        self.assertEqual(list(monitor.history_rows(rows,self.now)), [[self.now,76000,85000]])


if __name__ == "__main__":
    unittest.main()
