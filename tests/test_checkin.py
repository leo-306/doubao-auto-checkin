#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线单元测试：不联网、不读真实 Cookie，用假响应验证状态机与错误分类。"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import checkin  # noqa: E402


def detail_payload(checked_in, days=1, reward=200, total=200, kinds=("daily_signin",)):
    tasks = []
    for kind in kinds:
        task = {"task_kind": kind}
        if kind == "daily_signin":
            task["daily_checkin"] = {
                "checked_in_today": checked_in,
                "continuous_days": days,
                "reward": {"reward_amount": reward},
            }
        tasks.append(task)
    return {"code": 0, "data": {"tasks": tasks, "progress": {"total_amount": total}}}


class DeviceIdsTest(unittest.TestCase):
    def test_deterministic_and_format(self):
        a = checkin.device_ids_for("abc")
        b = checkin.device_ids_for("abc")
        c = checkin.device_ids_for("xyz")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertTrue(a[0].startswith("76") and len(a[0]) == 10)
        self.assertEqual(len(a[1]), 16)


class StatusParseTest(unittest.TestCase):
    def test_checked_in(self):
        with mock.patch.object(checkin, "_request_with_retry", return_value=detail_payload(True, 4, 200, 6900)):
            st = checkin.fetch_status("c=1", "seed")
        self.assertTrue(st["checked_in"])
        self.assertEqual((st["continuous_days"], st["reward_amount"], st["total_amount"]), (4, 200, 6900))

    def test_not_checked_in(self):
        with mock.patch.object(checkin, "_request_with_retry", return_value=detail_payload(False, 3, 200, 6700)):
            st = checkin.fetch_status("c=1", "seed")
        self.assertFalse(st["checked_in"])

    def test_no_signin_task(self):
        payload = detail_payload(False, kinds=("chat_activity", "c2b_guide"))
        with mock.patch.object(checkin, "_request_with_retry", return_value=payload):
            with self.assertRaises(checkin.CheckinError) as ctx:
                checkin.fetch_status("c=1", "seed")
        self.assertEqual(ctx.exception.code, "NO_TASK")
        self.assertIn("chat_activity", ctx.exception.message)

    def test_auth_expired(self):
        with mock.patch.object(checkin, "_request_with_retry", return_value={"code": 710012001, "msg": "login"}):
            with self.assertRaises(checkin.CheckinError) as ctx:
                checkin.fetch_status("c=1", "seed")
        self.assertEqual(ctx.exception.code, "AUTH_EXPIRED")

    def test_system_error_code_is_retryable_on_detail(self):
        with mock.patch.object(checkin, "_request_with_retry", return_value={"code": 710010702, "msg": "系统错误"}):
            with self.assertRaises(checkin.CheckinError) as ctx:
                checkin.fetch_status("c=1", "seed")
        self.assertEqual(ctx.exception.code, "API_BAD_RESPONSE")


class ClaimTest(unittest.TestCase):
    def test_signed(self):
        with mock.patch.object(checkin, "_request_with_retry", return_value={"code": 0, "data": {"reward_amount": 200}}):
            res = checkin.claim("c=1", "seed")
        self.assertEqual(res, {"state": "signed", "credit": 200})

    def test_idempotent(self):
        with mock.patch.object(checkin, "_request_with_retry", return_value={"code": 0, "data": {"idempotent": True}}):
            res = checkin.claim("c=1", "seed")
        self.assertEqual(res["state"], "already")

    def test_system_error_is_claim_refused(self):
        with mock.patch.object(checkin, "_request_with_retry", return_value={"code": 710010702, "msg": "系统错误"}):
            with self.assertRaises(checkin.CheckinError) as ctx:
                checkin.claim("c=1", "seed")
        self.assertEqual(ctx.exception.code, "CLAIM_REFUSED")


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(checkin, "DATA_DIR", self.tmp.name),
            mock.patch.object(checkin, "RESULT_PATH", os.path.join(self.tmp.name, "last-result.json")),
            # 单元测试不碰真实浏览器端口 / 环境变量
            mock.patch.dict(os.environ, {"DOUBAO_TRANSPORT": "http"}, clear=False),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_run_already_when_checked_in(self):
        st = {"checked_in": True, "continuous_days": 4, "reward_amount": 200, "total_amount": 6900}
        with mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", return_value=st), \
             mock.patch.object(checkin, "claim") as claim_mock:
            payload = checkin.cmd_run("run")
        self.assertEqual(payload["result"], "ALREADY")
        claim_mock.assert_not_called()

    def test_run_success(self):
        before = {"checked_in": False, "continuous_days": 3, "reward_amount": 200, "total_amount": 6700}
        after = {"checked_in": True, "continuous_days": 4, "reward_amount": 200, "total_amount": 6900}
        with mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", side_effect=[before, after]), \
             mock.patch.object(checkin, "claim", return_value={"state": "signed", "credit": 200}):
            payload = checkin.cmd_run("run")
        self.assertEqual(payload["result"], "SUCCESS")
        self.assertEqual(payload["gained"], 200)
        self.assertIn("+200", payload["report"])
        self.assertIn("连续 4 天", payload["report"])
        self.assertEqual(payload["continuous_days"], 4)

    def test_run_claim_idempotent_becomes_already(self):
        before = {"checked_in": False, "continuous_days": 3, "reward_amount": 200, "total_amount": 6700}
        with mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", return_value=before), \
             mock.patch.object(checkin, "claim", return_value={"state": "already"}):
            payload = checkin.cmd_run("run")
        self.assertEqual(payload["result"], "ALREADY")

    def test_error_auth_expired(self):
        with mock.patch.object(checkin, "load_cookie",
                               side_effect=checkin.CheckinError("AUTH_EXPIRED", "登录过期")):
            payload = checkin.cmd_run("run")
        self.assertEqual(payload["result"], "ERROR")
        self.assertEqual(payload["error"], "AUTH_EXPIRED")
        self.assertTrue(payload["needs_attention"])

    def test_poll_fast_path(self):
        checkin.emit("ALREADY", "今日已签到（本次跳过）")
        with mock.patch.object(checkin, "load_cookie") as load_mock:
            payload = checkin.cmd_run("poll")
        self.assertEqual(payload["result"], "ALREADY")
        load_mock.assert_not_called()

    def test_poll_does_not_repeat_refused_claim(self):
        checkin.emit("ERROR", "服务端拒绝领取", True, error="CLAIM_REFUSED")
        before = {"checked_in": False, "continuous_days": 4, "reward_amount": 200, "total_amount": 6900}
        with mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", return_value=before), \
             mock.patch.object(checkin, "claim") as claim_mock:
            payload = checkin.cmd_run("poll")
        self.assertEqual(payload["result"], "ERROR")
        self.assertEqual(payload["error"], "CLAIM_REFUSED")
        claim_mock.assert_not_called()


class UIFallbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(checkin, "DATA_DIR", self.tmp.name),
            mock.patch.object(checkin, "RESULT_PATH", os.path.join(self.tmp.name, "last-result.json")),
            mock.patch.dict(os.environ, {"DOUBAO_TRANSPORT": "auto"}, clear=False),
        ]
        for p in self.patches:
            p.start()
        self.before = {"checked_in": False, "continuous_days": 4, "reward_amount": 200, "total_amount": 6900}
        self.after = {"checked_in": True, "continuous_days": 5, "reward_amount": 200, "total_amount": 7100}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_http_success_does_not_click(self):
        with mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", side_effect=[self.before, self.after]), \
             mock.patch.object(checkin, "claim", return_value={"state": "signed", "credit": 200}), \
             mock.patch.object(checkin, "ui_click_checkin") as ui_mock:
            payload = checkin.cmd_run("run")
        self.assertEqual(payload["result"], "SUCCESS")
        self.assertEqual(payload["source"], "测试")
        ui_mock.assert_not_called()

    def test_http_refused_falls_back_to_ui_click(self):
        def fake_fetch(cookie, seed):
            return self.before

        with mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", side_effect=fake_fetch), \
             mock.patch.object(checkin, "claim", side_effect=checkin.CheckinError("CLAIM_REFUSED", "服务端拒绝领取")), \
             mock.patch.object(checkin, "ui_click_checkin", return_value={
                 "result": "SUCCESS", "report": "签到成功，+200 额度", "reward": 200}) as ui_mock:
            payload = checkin.cmd_run("run")
        ui_mock.assert_called_once_with()
        self.assertEqual(payload["result"], "UNCONFIRMED")
        self.assertTrue(payload["needs_attention"])

    def test_http_refused_ui_confirmed_success(self):
        calls = []

        def fake_fetch(cookie, seed):
            calls.append(1)
            return self.before if len(calls) == 1 else self.after

        with mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", side_effect=fake_fetch), \
             mock.patch.object(checkin, "claim", side_effect=checkin.CheckinError("CLAIM_REFUSED", "服务端拒绝领取")), \
             mock.patch.object(checkin, "ui_click_checkin", return_value={
                 "result": "SUCCESS", "report": "签到成功，+200 额度", "reward": 200, "evidence": "弹窗"}):
            payload = checkin.cmd_run("run")
        self.assertEqual(payload["result"], "SUCCESS")
        self.assertIn("点击兜底", payload["source"])
        self.assertEqual(payload["gained"], 200)

    def test_http_refused_ui_already_confirmed_by_http(self):
        with mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", side_effect=[self.before, self.after]), \
             mock.patch.object(checkin, "claim", side_effect=checkin.CheckinError("CLAIM_REFUSED", "服务端拒绝领取")), \
             mock.patch.object(checkin, "ui_click_checkin", return_value={"result": "ALREADY", "report": "今日已签到"}):
            payload = checkin.cmd_run("run")
        self.assertEqual(payload["result"], "ALREADY")
        self.assertIn("连续 5 天", payload["report"])

    def test_http_refused_ui_already_not_trusted_without_http(self):
        # 界面文案可能误匹配聊天记录：接口回查未签时绝不能报 ALREADY
        with mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", return_value=self.before), \
             mock.patch.object(checkin, "claim", side_effect=checkin.CheckinError("CLAIM_REFUSED", "服务端拒绝领取")), \
             mock.patch.object(checkin, "ui_click_checkin", return_value={"result": "ALREADY", "report": "今日已签到"}):
            payload = checkin.cmd_run("run")
        self.assertEqual(payload["result"], "ERROR")
        self.assertEqual(payload["error"], "CLAIM_REFUSED")
        self.assertIn("未确认成功", payload["report"])

    def test_http_refused_ui_need_ax_keeps_root_cause(self):
        with mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", return_value=self.before), \
             mock.patch.object(checkin, "claim", side_effect=checkin.CheckinError("CLAIM_REFUSED", "服务端拒绝领取")), \
             mock.patch.object(checkin, "ui_click_checkin", side_effect=checkin.CheckinError("NEED_AX", "需要勾选辅助功能")):
            payload = checkin.cmd_run("run")
        self.assertEqual(payload["error"], "CLAIM_REFUSED")
        self.assertIn("点击兜底也失败", payload["report"])

    def test_http_transport_does_not_fallback(self):
        with mock.patch.dict(os.environ, {"DOUBAO_TRANSPORT": "http"}, clear=False), \
             mock.patch.object(checkin, "load_cookie", return_value=("c=1", "测试")), \
             mock.patch.object(checkin, "load_seed", return_value="seed"), \
             mock.patch.object(checkin, "fetch_status", return_value=self.before), \
             mock.patch.object(checkin, "claim", side_effect=checkin.CheckinError("CLAIM_REFUSED", "服务端拒绝领取")), \
             mock.patch.object(checkin, "ui_click_checkin") as ui_mock:
            payload = checkin.cmd_run("run")
        self.assertEqual(payload["error"], "CLAIM_REFUSED")
        ui_mock.assert_not_called()

    def test_api_url_uses_desktop_client_params(self):
        url = checkin.api_url(checkin.DETAIL_URL, "seed")
        self.assertIn("aid=582478", url)
        self.assertIn("pc_version=" + checkin.CLIENT_VERSION, url)
        self.assertIn("doubao_device_platform=desktop", url)
        self.assertIn("web_tab_id=", url)
        self.assertIn("runtime=local_web", url)


class SeedTest(unittest.TestCase):
    def test_seed_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(checkin, "DATA_DIR", tmp), \
                 mock.patch.object(checkin, "DEVICE_PATH", os.path.join(tmp, "device.json")):
                s1 = checkin.load_seed()
                s2 = checkin.load_seed()
        self.assertTrue(s1)
        self.assertEqual(s1, s2)


if __name__ == "__main__":
    unittest.main(verbosity=2)