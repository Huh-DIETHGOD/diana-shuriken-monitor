"""Offline ServerChan checks. No credentials or external requests required."""

import json
import unittest
from unittest.mock import patch

import notify


class NotificationTests(unittest.TestCase):
    def setUp(self):
        mock_https = patch("notify.http.client.HTTPSConnection")
        self.https = mock_https.start()
        self.addCleanup(mock_https.stop)
        self.conn = self.https.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = b'{"code":0,"data":{"pushid":42}}'
        self.cfg = {"kind": "serverchan", "sendkey": "SCTdemo_test-01"}

    def test_log_only(self):
        notify.send({"kind": "log"}, "模拟", "本地")
        self.https.assert_not_called()

    def test_bad_config_rejected_locally(self):
        for cfg in (None, {}, {"kind": "wrong"}, {"kind": "serverchan"}):
            with self.assertRaises(ValueError):
                notify.validate(cfg)
        for key in (None, "", "SCT", "SCTabc/x", "sctpabct123", "SCTx?x", "SCTabc\n"):
            with self.assertRaises(ValueError):
                notify.send(dict(self.cfg, sendkey=key), "测试", "模拟")
        with self.assertRaises(ValueError):
            notify.send(self.cfg, " \r\n ", "")
        self.https.assert_not_called()

    def test_turbo_request(self):
        content = "买一 79,500\n\n卖一 89,500"
        notify.send(self.cfg, "Diana\r\n卖出", content)
        self.assertEqual(self.https.call_args.args, ("sctapi.ftqq.com",))
        method, path, data, headers = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/SCTdemo_test-01.send"))
        self.assertEqual(json.loads(data), {"title": "Diana 卖出", "desp": content})
        self.assertIn("application/json", headers["Content-Type"])
        self.conn.close.assert_called_once()

    def test_sc3_request(self):
        notify.send(dict(self.cfg, sendkey="sctp123tdemo"), "测试" * 24, "正文")
        self.assertEqual(self.https.call_args.args, ("123.push.ft07.com",))
        self.assertEqual(self.conn.request.call_args.args[1], "/send/sctp123tdemo.send")
        self.assertEqual(len(json.loads(self.conn.request.call_args.args[2])["title"]), 32)

    def test_unsuccessful_ack_is_sanitized(self):
        for raw in (b"bad", b"[]", b"{}", b'{"code":false}', b'{"code":1,"message":"SCTdemo_test-01"}'):
            self.response.read.return_value = raw
            with self.assertRaises(RuntimeError) as ctx:
                notify.send(self.cfg, "测试", "")
            self.assertNotIn(self.cfg["sendkey"], str(ctx.exception))

    def test_http_errors_and_redirects(self):
        for status in (302, 429, 503):
            self.response.status = status
            with self.assertRaisesRegex(RuntimeError, str(status)):
                notify.send(self.cfg, "测试", "")
        self.assertEqual(self.conn.request.call_count, 3)

    def test_broken_connection_does_not_log_credentials(self):
        self.conn.request.side_effect = OSError("failed at https://example.com/SCTdemo_test-01.send")
        with self.assertRaises(RuntimeError) as ctx:
            notify.send(self.cfg, "测试", "")
        self.assertNotIn(self.cfg["sendkey"], str(ctx.exception))
        self.assertTrue(ctx.exception.__suppress_context__)
        self.conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
