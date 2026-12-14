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

    def test_persistent_dedup_and_failed_delivery(self):
        self.send.side_effect = RuntimeError("模拟网络故障")
        with self.assertRaises(RuntimeError):
            self.check()
        self.assertFalse((self.data / "state.json").exists())
        self.send.side_effect = None
        self.check()
        self.check()
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(len((self.data/"alerts.jsonl").read_text().splitlines()), 1)
        for f in self.data.iterdir():
            self.assertNotIn("SCTmock", f.read_text())

    def test_ignore_stale_data(self):
        self.book["lastUpdated"] -= 7200*1000
        with self.assertRaises(ValueError):
            self.check()
        self.send.assert_not_called()

    def test_cooldown_after_http_429(self):
        self.send.side_effect = monitor.notify.RateLimited("429")
        with patch("monitor.time.time", return_value=self.now):
            with self.assertRaises(monitor.notify.RateLimited):
                self.check()
        self.send.side_effect = None
        self.assertIn("暂停", self.check())
        self.assertEqual(self.send.call_count, 1)
        self.now += 25*st.H
        self.election["lastUpdated"] = self.book["lastUpdated"] = self.now*1000
        self.check()
        self.assertEqual(self.send.call_count, 2)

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
        self.send.assert_called_once()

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
