#!/usr/bin/env python3
"""QQ 桥 mock 测试：全部本地、假数据，不连网、不碰真实密钥。
运行：<venv>/bin/python -m unittest discover -s tests -v
（需 cryptography；websockets 不需要，网关层不在单测范围。）
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="qq-bridge-test-")
os.environ["QQ_BRIDGE_DIR"] = TMP
os.environ["QQ_DATA_DIR"] = str(Path(TMP) / "data")
os.environ["QQ_HOOK_STATE_DIR"] = str(Path(TMP) / "state")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))
import qqbot  # noqa: E402


def make_cfg(**over):
    cfg = dict(qqbot.DEFAULT_CONFIG)
    cfg.update(over)
    return cfg


class FakeClock:
    def __init__(self, t=1_800_000_000):
        self.t = t

    def __call__(self):
        return self.t


class TestCrypto(unittest.TestCase):
    def test_roundtrip_and_perms(self):
        qqbot.encrypt_secret("fake-app-id", "fake-secret-value")
        app_id, secret = qqbot.decrypt_secret()
        self.assertEqual((app_id, secret),
                         ("fake-app-id", "fake-secret-value"))
        for name in ("secret.enc", ".key"):
            mode = oct((qqbot.DATA / name).stat().st_mode)[-3:]
            self.assertEqual(mode, "600", name)
        self.assertEqual(oct(qqbot.DATA.stat().st_mode)[-3:], "700")
        # 密文文件不含明文
        blob = (qqbot.DATA / "secret.enc").read_text()
        self.assertNotIn("fake-secret-value", blob)


class TestToken(unittest.TestCase):
    def test_refresh_before_expiry(self):
        clock = FakeClock()
        calls = []

        def fetcher():
            calls.append(clock.t)
            return {"access_token": f"tok{len(calls)}", "expires_in": 7200}

        tm = qqbot.TokenManager("id", "sec", fetcher=fetcher, clock=clock)
        self.assertEqual(tm.token(), "tok1")
        clock.t += 7000  # 未到提前续期点（7200-120=7080）
        self.assertEqual(tm.token(), "tok1")
        clock.t += 100   # 过续期点
        self.assertEqual(tm.token(), "tok2")
        self.assertEqual(len(calls), 2)

    def test_token_failure_raises(self):
        tm = qqbot.TokenManager("id", "sec",
                                fetcher=lambda: {"code": 40001})
        with self.assertRaises(RuntimeError):
            tm.token()


class TestEvents(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.queue = qqbot.PendingQueue(
            Path(TMP) / "state" / f"pending-{self.id()}.json")
        cfg = make_cfg(owner_c2c_openid="OWNER_C2C",
                       owner_group_openids=["OWNER_GROUP"])
        self.bridge = qqbot.Bridge(cfg, queue=self.queue, clock=self.clock)

    def c2c(self, sender, msg_id="m1", content="你好"):
        return self.bridge.handle_event("C2C_MESSAGE_CREATE", {
            "id": msg_id, "content": content,
            "author": {"user_openid": sender},
            "timestamp": "2026-12-23T21:00:00+08:00"})

    def group(self, sender, msg_id="g1", content="@Muse 在吗"):
        return self.bridge.handle_event("GROUP_AT_MESSAGE_CREATE", {
            "id": msg_id, "content": content, "group_openid": "GRP1",
            "author": {"member_openid": sender},
            "timestamp": "2026-12-23T21:00:00+08:00"})

    def test_owner_c2c_queued(self):
        e = self.c2c("OWNER_C2C")
        self.assertEqual(e["role"], "owner")
        self.assertFalse(e["restricted"])
        self.assertEqual(e["session_type"], "c2c")
        self.assertEqual(self.queue.count(), 1)

    def test_stranger_c2c_ignored_and_recorded(self):
        self.assertIsNone(self.c2c("STRANGER"))
        self.assertEqual(self.queue.count(), 0)
        log = (qqbot.DATA / "unknown-senders.log").read_text()
        self.assertIn("STRANGER", log)

    def test_owner_group_and_guest_group(self):
        e1 = self.group("OWNER_GROUP", "g1")
        self.assertEqual((e1["role"], e1["restricted"]), ("owner", False))
        e2 = self.group("GUEST1", "g2")
        self.assertEqual((e2["role"], e2["restricted"]), ("guest", True))
        self.assertEqual(e2["group_openid"], "GRP1")

    def test_group_disabled_ignores_group_keeps_c2c(self):
        cfg = make_cfg(owner_c2c_openid="OWNER_C2C",
                       owner_group_openids=["OWNER_GROUP"],
                       group_enabled=False)
        gate = qqbot.Gatekeeper(cfg, clock=self.clock)
        self.assertEqual(gate.classify("group", "OWNER_GROUP"),
                         ("ignore", "group_disabled"))
        self.assertEqual(gate.classify("group", "GUEST1"),
                         ("ignore", "group_disabled"))
        self.assertEqual(gate.classify("c2c", "OWNER_C2C"),
                         ("owner", ""))

    def test_dedup_same_msg_id(self):
        self.assertIsNotNone(self.c2c("OWNER_C2C", "dup1"))
        self.assertIsNone(self.c2c("OWNER_C2C", "dup1"))
        self.assertEqual(self.queue.count(), 1)

    def test_guest_cooldown_and_daily_limit(self):
        self.assertIsNotNone(self.group("GUEST2", "a1"))
        # 冷却内（60s）第二条被拦
        self.assertIsNone(self.group("GUEST2", "a2"))
        # 过冷却放行
        self.clock.t += 61
        self.assertIsNotNone(self.group("GUEST2", "a3"))

    def test_guest_daily_total_limit(self):
        cfg = make_cfg(owner_group_openids=[],
                       guest_cooldown_secs=0, guest_daily_limit=100,
                       guest_daily_total_limit=2)
        bridge = qqbot.Bridge(cfg, queue=self.queue, clock=self.clock)
        # 注意 guest-state 与其他用例共享文件，先清掉
        (qqbot.DATA / "guest-state.json").unlink(missing_ok=True)
        bridge.gate = qqbot.Gatekeeper(cfg, clock=self.clock)
        for i in range(2):
            e = bridge.handle_event("GROUP_AT_MESSAGE_CREATE", {
                "id": f"t{i}", "content": "hi", "group_openid": "GRP1",
                "author": {"member_openid": f"U{i}"}})
            self.assertIsNotNone(e)
        e = bridge.handle_event("GROUP_AT_MESSAGE_CREATE", {
            "id": "t3", "content": "hi", "group_openid": "GRP1",
            "author": {"member_openid": "U3"}})
        self.assertIsNone(e)

    def test_auto_bind_default_off_and_on(self):
        # 默认关：未绑定时私聊被忽略
        cfg = make_cfg()
        b = qqbot.Bridge(cfg, queue=self.queue, clock=self.clock)
        self.assertIsNone(b.handle_event("C2C_MESSAGE_CREATE", {
            "id": "x1", "content": "hi",
            "author": {"user_openid": "FIRST"}}))
        # 开关开：首个私聊者绑定为主人并落盘
        cfg2 = make_cfg(auto_bind_first_c2c=True)
        b2 = qqbot.Bridge(cfg2, queue=self.queue, clock=self.clock)
        e = b2.handle_event("C2C_MESSAGE_CREATE", {
            "id": "x2", "content": "hi",
            "author": {"user_openid": "FIRST"}})
        self.assertEqual(e["role"], "owner")
        saved = json.loads((qqbot.DATA / "config.json").read_text())
        self.assertEqual(saved["owner_c2c_openid"], "FIRST")
        # 还原，避免污染其他用例
        qqbot.save_config(make_cfg())


class TestQueue(unittest.TestCase):
    def test_append_read_and_corrupt_quarantine(self):
        q = qqbot.PendingQueue(Path(TMP) / "state" / "q1.json")
        q.append({"message_id": "1"})
        q.append({"message_id": "2"})
        self.assertEqual(q.count(), 2)
        q.path.write_text("{broken", encoding="utf-8")
        q.append({"message_id": "3"})  # 损坏文件被隔离，不丢新消息
        self.assertEqual(q.count(), 1)
        self.assertTrue(list(q.path.parent.glob("q1.json.corrupt-*")))


class TestSend(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def http(url, headers, payload):
            self.calls.append((url, headers, payload))
            return 200, '{"id":"reply1"}'

        tm = qqbot.TokenManager(
            "id", "sec",
            fetcher=lambda: {"access_token": "tok", "expires_in": 7200})
        self.sender = qqbot.Sender(tm, http_post=http)

    def test_c2c_and_group_urls_and_seq(self):
        r = self.sender.send("c2c", "USER1", "msgA", "回复一", key="k1")
        self.assertTrue(r["ok"])
        url, headers, payload = self.calls[-1]
        self.assertTrue(url.endswith("/v2/users/USER1/messages"))
        self.assertEqual(headers["Authorization"], "QQBot tok")
        self.assertEqual(payload["msg_id"], "msgA")
        seq1 = payload["msg_seq"]
        self.sender.send("group", "GRP1", "msgA", "回复二", key="k2")
        url, _, payload = self.calls[-1]
        self.assertTrue(url.endswith("/v2/groups/GRP1/messages"))
        self.assertEqual(payload["msg_seq"], seq1 + 1)  # 同 msg_id 递增

    def test_idempotent_key(self):
        self.sender.send("c2c", "USER1", "msgB", "hi", key="dup-key")
        n = len(self.calls)
        r = self.sender.send("c2c", "USER1", "msgB", "hi", key="dup-key")
        self.assertEqual(r["error"], "SEND_ALREADY_SENT")
        self.assertEqual(len(self.calls), n)  # 没真发

    def test_long_text_split(self):
        text = "第一段。\n" + "长" * 4000
        r = self.sender.send("c2c", "USER1", "msgC", text, key="k3")
        self.assertTrue(r["ok"])
        self.assertGreaterEqual(r["parts"], 3)
        for _, _, payload in self.calls[-r["parts"]:]:
            self.assertLessEqual(len(payload["content"]),
                                 qqbot.MAX_CHARS)

    def test_http_failure_reported_not_silent(self):
        tm = qqbot.TokenManager(
            "id", "sec",
            fetcher=lambda: {"access_token": "tok", "expires_in": 7200})
        sender = qqbot.Sender(tm, http_post=lambda u, h, p: (400, "bad"))
        r = sender.send("c2c", "USER1", "msgD", "hi", key="k4")
        self.assertFalse(r["ok"])
        self.assertIn("HTTP 400", r["error"])

    def test_split_text_edges(self):
        self.assertEqual(qqbot.split_text(""), [])
        self.assertEqual(qqbot.split_text("短"), ["短"])
        parts = qqbot.split_text("a" * 1500 + "\n" + "b" * 10)
        self.assertEqual(len(parts), 2)


if __name__ == "__main__":
    unittest.main()
