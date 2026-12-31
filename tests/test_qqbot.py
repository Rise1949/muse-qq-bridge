#!/usr/bin/env python3
"""QQ 桥 mock 测试：全部本地、假数据，不连网、不碰真实密钥。
运行：<venv>/bin/python -m unittest discover -s tests -v
（需 cryptography；websockets 不需要，网关层不在单测范围。）
"""
import json
import os
import sys
import tempfile
import time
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
        self.bridge = qqbot.Bridge(
            cfg, queue=self.queue, clock=self.clock,
            seen_store=qqbot.SeenStore(
                Path(TMP) / "data" / f"seen-{self.id()}.json",
                clock=self.clock))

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

    def test_voice_asr_text_queued(self):
        e = self.bridge.handle_event("C2C_MESSAGE_CREATE", {
            "id": "v1", "content": "",
            "author": {"user_openid": "OWNER_C2C"},
            "attachments": [{
                "content_type": "voice",
                "url": "https://example.com/a.silk",
                "voice_wav_url": "https://example.com/a.wav",
                "asr_refer_text": "明天记得开会"}],
            "timestamp": "2026-12-29T01:30:00+08:00"})
        self.assertIn("[语音转文字] 明天记得开会", e["content"])
        self.assertEqual(e["voices"], [])

    def test_voice_no_asr_downloads_wav(self):
        cfg = make_cfg(owner_c2c_openid="OWNER_C2C")
        wav = b"RIFF" + b"\x24\x00\x00\x00" + b"WAVEfmt "
        b = qqbot.Bridge(
            cfg, queue=self.queue, clock=time.time,
            voice_fetcher=lambda u: wav,
            seen_store=qqbot.SeenStore(
                Path(TMP) / "data" / f"seen-voice-{self.id()}.json",
                clock=self.clock))
        e = b.handle_event("C2C_MESSAGE_CREATE", {
            "id": "v2", "content": "",
            "author": {"user_openid": "OWNER_C2C"},
            "attachments": [{
                "content_type": "voice",
                "url": "https://example.com/a.silk",
                "voice_wav_url": "https://example.com/a.wav",
                "asr_refer_text": ""}],
            "timestamp": "2026-12-29T01:30:00+08:00"})
        self.assertEqual(len(e["voices"]), 1)
        self.assertTrue(e["voices"][0].endswith(".wav"))
        self.assertTrue(Path(e["voices"][0]).is_file())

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


PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-body"
JPG = b"\xff\xd8\xff\xe0" + b"fake-jpg-body"


class TestImages(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock(int(time.time()))  # 清理按 mtime 算，需真实时间
        self.queue = qqbot.PendingQueue(
            Path(TMP) / "state" / f"pending-img-{self.id()}.json")
        cfg = make_cfg(owner_c2c_openid="OWNER_C2C",
                       owner_group_openids=["OWNER_GROUP"],
                       guest_cooldown_secs=0)
        self.bridge = qqbot.Bridge(
            cfg, queue=self.queue, clock=self.clock,
            image_fetcher=lambda url: PNG)

    def test_extract_attachments_and_quoted(self):
        atts = qqbot.extract_image_attachments({
            "attachments": [
                {"url": "https://x/1.png", "content_type": "image/png"},
                {"url": "https://x/2.mp4", "content_type": "video/mp4"},
                {"url": "https://x/1.png", "content_type": "image/png"}],
            "msg_elements": [{"content": "引用文字", "attachments": [
                {"url": "https://x/3.jpg", "content_type": "image/jpeg"}]}]})
        self.assertEqual([a["url"] for a in atts],
                         ["https://x/1.png", "https://x/3.jpg"])

    def test_extract_nested_quoted_image(self):
        # QQ msg_elements 递归：引用元素(103)嵌套里才有图片附件
        atts = qqbot.extract_image_attachments({
            "content": "评价一下", "message_type": 103,
            "msg_elements": [{
                "message_type": 103, "content": "[图片]",
                "msg_elements": [{
                    "content": "",
                    "attachments": [{
                        "url": "https://x/nested.jpg",
                        "content_type": "image/jpeg"}]}]}],
            "parallel_message": {"attachments": [{
                "url": "https://x/parallel.png",
                "content_type": "image/png"}]}})
        self.assertEqual([a["url"] for a in atts],
                         ["https://x/nested.jpg",
                          "https://x/parallel.png"])
        # 图片卡片预览图
        atts = qqbot.extract_image_attachments({
            "ark_data": {"ark_type": "picture",
                         "fields": {"preview": "https://x/card.jpg"}}})
        self.assertEqual([a["url"] for a in atts], ["https://x/card.jpg"])

    def test_quote_structure_summary_is_safe(self):
        s = qqbot.quote_structure_summary({
            "id": "SECRET_ID", "content": "私密正文",
            "author": {"member_openid": "OPENID_FULL_VALUE"},
            "message_type": 103,
            "msg_elements": [{"message_type": 103, "content": "被引正文",
                              "attachments": [{
                                  "url": "https://x/secret.jpg?rkey=abc",
                                  "content_type": "image/jpeg"}]}],
            "ext": ["ref_msg_idx=IDX_SECRET", "auth_token=TOKEN_SECRET"]})
        for leak in ("私密正文", "被引正文", "OPENID_FULL_VALUE",
                     "secret.jpg", "rkey", "IDX_SECRET", "TOKEN_SECRET"):
            self.assertNotIn(leak, s)
        self.assertIn("image/jpeg", s)
        self.assertIn("ref_msg_idx", s)

    def test_sniff_and_limits(self):
        self.assertEqual(qqbot.sniff_image_ext(PNG), ".png")
        self.assertEqual(qqbot.sniff_image_ext(JPG), ".jpg")
        self.assertEqual(qqbot.sniff_image_ext(b"GIF89a...."), ".gif")
        self.assertEqual(qqbot.sniff_image_ext(b"RIFF....WEBP.."), ".webp")
        self.assertEqual(qqbot.sniff_image_ext(b"not an image"), "")
        # 格式不支持 / 超大小 / 非 http(s) 都拒绝
        self.assertIsNone(qqbot.download_image(
            "https://x/a", fetcher=lambda u: b"hello", clock=self.clock))
        big = PNG + b"x" * qqbot.MAX_IMAGE_BYTES
        self.assertIsNone(qqbot.download_image(
            "https://x/a", fetcher=lambda u: big, clock=self.clock))
        self.assertIsNone(qqbot.download_image(
            "file:///etc/passwd", fetcher=lambda u: PNG, clock=self.clock))

    def test_owner_image_queued_with_path_and_perms(self):
        e = self.bridge.handle_event("C2C_MESSAGE_CREATE", {
            "id": "img1", "content": "看看这张",
            "author": {"user_openid": "OWNER_C2C"},
            "attachments": [{"url": "https://x/1.png",
                             "content_type": "image/png"}]})
        self.assertEqual(len(e["images"]), 1)
        p = Path(e["images"][0])
        self.assertTrue(p.is_file())
        self.assertEqual(p.read_bytes(), PNG)
        self.assertEqual(oct(p.stat().st_mode)[-3:], "600")
        self.assertEqual(oct(p.parent.stat().st_mode)[-3:], "700")
        self.assertNotIn("OWNER", p.name)

    def test_guest_image_allowed_stranger_not_downloaded(self):
        calls = []
        self.bridge._image_fetcher = lambda u: calls.append(u) or PNG
        e = self.bridge.handle_event("GROUP_AT_MESSAGE_CREATE", {
            "id": "img2", "content": "@Muse 这是啥", "group_openid": "GRP1",
            "author": {"member_openid": "GUEST_IMG"},
            "attachments": [{"url": "https://x/2.png",
                             "content_type": "image/png"}]})
        self.assertEqual(e["role"], "guest")
        self.assertEqual(len(e["images"]), 1)
        # 陌生人私聊：忽略且不下载
        self.assertIsNone(self.bridge.handle_event("C2C_MESSAGE_CREATE", {
            "id": "img3", "content": "",
            "author": {"user_openid": "STRANGER_IMG"},
            "attachments": [{"url": "https://x/3.png",
                             "content_type": "image/png"}]}))
        self.assertEqual(len(calls), 1)

    def test_download_failure_keeps_message(self):
        def boom(url):
            raise OSError("network down")
        self.bridge._image_fetcher = boom
        e = self.bridge.handle_event("C2C_MESSAGE_CREATE", {
            "id": "img4", "content": "图呢",
            "author": {"user_openid": "OWNER_C2C"},
            "attachments": [{"url": "https://x/4.png",
                             "content_type": "image/png"}]})
        self.assertIsNotNone(e)
        self.assertEqual(e["images"], [])
        self.assertIn("下载失败", e["content"])
        self.assertEqual(e["image_urls"], ["https://x/4.png"])

    def test_group_message_at_bot_queued_with_quoted_image(self):
        # 开「全部消息」后 @ 可能只以 GROUP_MESSAGE_CREATE 到达，
        # 靠正文 <@机器人id> 识别，不能被上下文分支吞掉
        self.bridge.bot_openid = "BOTID123"
        e = self.bridge.handle_event("GROUP_MESSAGE_CREATE", {
            "id": "gm1", "content": "<@BOTID123> 评价一下",
            "group_openid": "GRP1",
            "author": {"member_openid": "OWNER_GROUP"},
            "msg_elements": [{"message_type": 103, "attachments": [{
                "url": "https://x/q.jpg", "content_type": "image/jpeg"}]}]})
        self.assertIsNotNone(e)
        self.assertEqual(e["role"], "owner")
        self.assertEqual(len(e["images"]), 1)
        # 非 @ 的全部消息：只记上下文不入队
        self.assertIsNone(self.bridge.handle_event("GROUP_MESSAGE_CREATE", {
            "id": "gm2", "content": "群友闲聊", "group_openid": "GRP1",
            "author": {"member_openid": "SOMEONE"}}))
        # @ 别人不是 @ 机器人
        self.assertIsNone(self.bridge.handle_event("GROUP_MESSAGE_CREATE", {
            "id": "gm3", "content": "<@OTHERUSER> 不是",
            "group_openid": "GRP1",
            "author": {"member_openid": "SOMEONE"}}))

    def test_image_disabled_no_download_no_relay(self):
        calls = []
        self.bridge.cfg["image_enabled"] = False
        self.bridge._image_fetcher = lambda u: calls.append(u) or PNG
        e = self.bridge.handle_event("C2C_MESSAGE_CREATE", {
            "id": "img-off", "content": "看看",
            "author": {"user_openid": "OWNER_C2C"},
            "attachments": [{"url": "https://x/off.png",
                             "content_type": "image/png"}]})
        self.assertEqual(calls, [])
        self.assertEqual(e["images"], [])
        self.assertEqual(e["image_urls"], [])
        self.assertIn("识图未开启", e["content"])

    def test_guest_image_disabled_owner_still_works(self):
        self.bridge.cfg["guest_image_enabled"] = False
        e = self.bridge.handle_event("GROUP_AT_MESSAGE_CREATE", {
            "id": "img-guest-off", "content": "@Muse 这是啥",
            "group_openid": "GRP1",
            "author": {"member_openid": "GUEST_IMG2"},
            "attachments": [{"url": "https://x/g.png",
                             "content_type": "image/png"}]})
        self.assertEqual(e["images"], [])
        self.assertEqual(e["image_urls"], [])
        self.assertIn("识图未开启", e["content"])
        e2 = self.bridge.handle_event("C2C_MESSAGE_CREATE", {
            "id": "img-owner-on", "content": "看看",
            "author": {"user_openid": "OWNER_C2C"},
            "attachments": [{"url": "https://x/o.png",
                             "content_type": "image/png"}]})
        self.assertEqual(len(e2["images"]), 1)

    def test_image_stats_counted(self):
        (qqbot.DATA / "image-stats.json").unlink(missing_ok=True)
        self.bridge.handle_event("C2C_MESSAGE_CREATE", {
            "id": "img-stats", "content": "",
            "author": {"user_openid": "OWNER_C2C"},
            "attachments": [{"url": "https://x/s.png",
                             "content_type": "image/png"}]})
        st = qqbot.image_stats_today(clock=self.clock)
        self.assertEqual(st["count"], 1)
        self.assertEqual(st["last_result"], "本地下载成功")

    def test_mentions_bot_variants(self):
        self.assertTrue(qqbot.mentions_bot(
            {"mentions": [{"id": "X", "is_you": True}]}, ""))
        self.assertTrue(qqbot.mentions_bot(
            {"mentions": [{"member_openid": "BOT1"}]}, "BOT1"))
        self.assertTrue(qqbot.mentions_bot(
            {"content": "<@BOT1> hi"}, "BOT1"))
        self.assertFalse(qqbot.mentions_bot(
            {"content": "<@OTHER> hi"}, "BOT1"))
        # @ 其他机器人：bot/is_bot 为真但 is_you 为假，不能误触发
        self.assertFalse(qqbot.mentions_bot(
            {"mentions": [{"id": "OTHERBOT", "is_you": False,
                           "bot": True, "is_bot": True}]}, "BOT1"))
        self.assertFalse(qqbot.mentions_bot({"content": "hi"}, ""))

    def test_event_structure_summary_is_safe(self):
        s = qqbot.event_structure_summary("GROUP_MESSAGE_CREATE", {
            "id": "SECRET_ID", "content": "<@BOT1> 私密正文",
            "author": {"member_openid": "OPENID_FULL_VALUE"},
            "mentions": [{"id": "BOT1", "is_you": True}],
            "msg_elements": [{"message_type": 103, "attachments": [{
                "url": "https://x/secret.jpg?rkey=abc",
                "content_type": "image/jpeg"}]}],
            "ext": ["auth_token=TOKEN_SECRET"]})
        for leak in ("私密正文", "OPENID_FULL_VALUE", "secret.jpg",
                     "rkey", "TOKEN_SECRET", "BOT1"):
            self.assertNotIn(leak, s)
        self.assertIn("image/jpeg", s)
        self.assertIn('"content_mentions": 1', s)

    def test_download_failure_reasons(self):
        self.assertEqual(qqbot.download_image_detailed(
            "file:///etc/passwd", fetcher=lambda u: PNG)[1], "bad_scheme")
        self.assertEqual(qqbot.download_image_detailed(
            "https://x/a", fetcher=lambda u: b"hello")[1], "bad_format")
        self.assertEqual(qqbot.download_image_detailed(
            "https://x/a", fetcher=lambda u: b"")[1], "empty")
        def boom(url):
            raise OSError("down")
        self.assertEqual(qqbot.download_image_detailed(
            "https://x/a", fetcher=boom)[1], "fetch_error")
        def classified(url):
            raise qqbot.ImageFetchError("proxy:read_timeout,direct:connect_timeout")
        self.assertEqual(qqbot.download_image_detailed(
            "https://x/a?rkey=secret", fetcher=classified)[1],
            "proxy:read_timeout,direct:connect_timeout")

    def test_cleanup_age_and_count(self):
        d = Path(TMP) / "images-cleanup"
        d.mkdir(parents=True, exist_ok=True)
        now = self.clock.t
        for i in range(5):
            p = d / f"{i}.png"
            p.write_bytes(PNG)
            os.utime(p, (now - i * 86400, now - i * 86400))
        # 保留 2 天：删掉 3、4 天前的两张
        removed = qqbot.cleanup_images(image_dir=d, clock=self.clock,
                                       keep_days=2, keep_max=200)
        self.assertEqual(removed, 2)
        self.assertEqual(len(list(d.iterdir())), 3)
        # 总数上限 2：再删最旧一张
        removed = qqbot.cleanup_images(image_dir=d, clock=self.clock,
                                       keep_days=365, keep_max=2)
        self.assertEqual(removed, 1)
        self.assertEqual(len(list(d.iterdir())), 2)


if __name__ == "__main__":
    unittest.main()


class TestInstantAndSeen(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.queue = qqbot.PendingQueue(
            Path(TMP) / "state" / f"pending-{self.id()}.json")
        cfg = make_cfg(owner_c2c_openid="OWNER_C2C",
                       owner_group_openids=["OWNER_GROUP"])
        self.sent = []

        def fake_send(session, to, msg_id, text, key=""):
            self.sent.append((session, to, msg_id, text, key))
            return {"ok": True, "parts": 1, "error": ""}

        self.seen_path = Path(TMP) / "data" / f"seen-{self.id()}.json"
        self.bridge = qqbot.Bridge(
            cfg, queue=self.queue, clock=self.clock,
            instant_sender=fake_send,
            seen_store=qqbot.SeenStore(self.seen_path, clock=self.clock))

    def group(self, sender, msg_id, content):
        return self.bridge.handle_event("GROUP_AT_MESSAGE_CREATE", {
            "id": msg_id, "content": content, "group_openid": "GRP",
            "author": {"member_openid": sender},
            "timestamp": "2026-12-26T02:30:00+08:00"})

    def test_guest_ping_instant_no_queue_no_quota(self):
        r = self.group("GUEST_PING", "p1", "<@BOT> /ping")
        self.assertEqual(r["instant"], "ping")
        self.assertEqual(self.queue.count(), 0)
        self.assertEqual(self.sent[0][3], "Pong！")
        # 不吃群友冷却：紧接着正常消息仍可入队
        r2 = self.group("GUEST_PING", "p2", "你好")
        self.assertIsNotNone(r2)
        self.assertEqual(self.queue.count(), 1)

    def test_owner_status_instant_guest_status_queued(self):
        r = self.group("OWNER_GROUP", "s1", "/status")
        self.assertEqual(r["instant"], "status")
        self.assertIn("QQ桥状态", self.sent[0][3])
        r2 = self.group("GUEST_STATUS", "s2", "/status")
        self.assertNotIn("instant", r2)  # 群友 /status 按普通消息入队
        self.assertEqual(self.queue.count(), 1)

    def test_seen_persists_across_restart(self):
        self.group("OWNER_GROUP", "d1", "你好")
        self.assertEqual(self.queue.count(), 1)
        # 模拟重启：新 Bridge + 同一 seen 文件，重投同一 msg_id 不重复入队
        cfg = make_cfg(owner_group_openids=["OWNER_GROUP"])
        bridge2 = qqbot.Bridge(
            cfg, queue=self.queue, clock=self.clock,
            seen_store=qqbot.SeenStore(self.seen_path, clock=self.clock))
        r = bridge2.handle_event("GROUP_AT_MESSAGE_CREATE", {
            "id": "d1", "content": "你好", "group_openid": "GRP",
            "author": {"member_openid": "OWNER_GROUP"}})
        self.assertIsNone(r)
        self.assertEqual(self.queue.count(), 1)

    def test_instant_command_parsing(self):
        self.assertEqual(qqbot.instant_command("<@x> /PING "), "ping")
        self.assertEqual(qqbot.instant_command("/status"), "status")
        self.assertEqual(qqbot.instant_command("/ping 一下"), "")
        self.assertEqual(qqbot.instant_command("你好"), "")

    def test_translate_faces(self):
        t = qqbot.translate_faces
        # ext 自带名字优先
        self.assertEqual(
            t('哈哈<faceType=1,faceId="13",ext="eyJ0ZXh0IjogIi/lkbLniZkifQ==">'),
            "哈哈[表情: 呲牙]")
        # ext 无名字时按 faceId 查表
        self.assertEqual(
            t('<faceType=1,faceId="178",ext="eyJ0ZXh0IjogIiJ9">'),
            "[表情: 斜眼笑]")
        # 自定义大表情包只留占位，不查 faceId 表
        self.assertEqual(
            t('<faceType=6,faceId="0",ext="eyJ0ZXh0IjogIiJ9">'),
            "[表情包]")
        self.assertEqual(t("<faceType=6>"), "[表情包]")
        # 表里没有的降级为 [表情]，原始标记不外泄
        self.assertEqual(t('<faceType=1,faceId="9999">'), "[表情]")
        # Unicode emoji 与普通文本不动
        self.assertEqual(t("🐒🐒 你好"), "🐒🐒 你好")
        self.assertEqual(t(""), "")

    def test_group_context_stores_translated_faces(self):
        qqbot.record_group_context(
            "GRP_FACE", "SENDER1",
            '看这个<faceType=6,faceId="0",ext="eyJ0ZXh0IjogIiJ9">')
        ctx = qqbot.recent_group_context("GRP_FACE")
        self.assertIn("看这个[表情包]", ctx)
        self.assertNotIn("faceType", ctx)


class TestInstantNoAt(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.queue = qqbot.PendingQueue(
            Path(TMP) / "state" / f"pending-{self.id()}.json")
        self.sent = []

        def fake_send(session, to, msg_id, text, key=""):
            self.sent.append((session, to, msg_id, text, key))
            return {"ok": True, "parts": 1, "error": ""}

        self.fake_send = fake_send

    def make_bridge(self, **over):
        cfg = make_cfg(owner_group_openids=["OWNER_GROUP"], **over)
        return qqbot.Bridge(
            cfg, queue=self.queue, clock=self.clock,
            instant_sender=self.fake_send,
            seen_store=qqbot.SeenStore(
                Path(TMP) / "data" / f"seen-{self.id()}-{len(over)}.json",
                clock=self.clock))

    def group_msg(self, bridge, sender, msg_id, content):
        return bridge.handle_event("GROUP_MESSAGE_CREATE", {
            "id": msg_id, "content": content, "group_openid": "GRP",
            "author": {"member_openid": sender}})

    def test_no_at_off_by_default(self):
        b = self.make_bridge()
        self.assertIsNone(self.group_msg(b, "GUEST_NA", "n1", "/ping"))
        self.assertEqual(self.sent, [])

    def test_no_at_ping_custom_reply_and_cooldown(self):
        b = self.make_bridge(instant_no_at_enabled=True,
                             ping_reply="在呢！")
        r = self.group_msg(b, "GUEST_NA", "n2", "/ping")
        self.assertEqual(r["instant"], "ping")
        self.assertEqual(self.sent[0][3], "在呢！")
        # 60 秒内第二次静默
        self.assertIsNone(self.group_msg(b, "GUEST_NA", "n3", "/ping"))
        self.assertEqual(len(self.sent), 1)
        # 主人不受冷却，/status 不 @ 可用
        r = self.group_msg(b, "OWNER_GROUP", "n4", "/status")
        self.assertEqual(r["instant"], "status")
        # 群友 /status 不 @ 不回
        self.assertIsNone(self.group_msg(b, "GUEST_NA", "n5", "/status"))


class TestPriorityAllowBlockSendImage(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.queue = qqbot.PendingQueue(
            Path(TMP) / "state" / f"pending-{self.id()}.json")

    def make_bridge(self, **over):
        cfg = make_cfg(owner_group_openids=["OWNER_GROUP"], **over)
        return qqbot.Bridge(
            cfg, queue=self.queue, clock=self.clock,
            seen_store=qqbot.SeenStore(
                Path(TMP) / "data" / f"seen-{self.id()}-{len(over)}.json",
                clock=self.clock))

    def group(self, bridge, sender, msg_id, content="你好", grp="GRP"):
        return bridge.handle_event("GROUP_AT_MESSAGE_CREATE", {
            "id": msg_id, "content": content, "group_openid": grp,
            "author": {"member_openid": sender}})

    def test_owner_jumps_queue(self):
        b = self.make_bridge()
        self.group(b, "GUEST_Q1", "q1")
        self.group(b, "GUEST_Q2", "q2")
        self.group(b, "OWNER_GROUP", "q3")
        msgs = json.loads(self.queue.path.read_text())["msgs"]
        self.assertEqual([m["message_id"] for m in msgs],
                         ["q3", "q1", "q2"])

    def test_group_allowlist_and_blocklist(self):
        b = self.make_bridge(group_allowlist=["GRP_OK"],
                             guest_blocklist=["BAD_GUY"])
        self.assertIsNone(self.group(b, "GUEST_A", "a1", grp="GRP_NO"))
        self.assertIsNone(self.group(b, "BAD_GUY", "a2", grp="GRP_OK"))
        self.assertIsNotNone(self.group(b, "GUEST_A", "a3", grp="GRP_OK"))
        # 主人不受名单限制
        self.assertIsNotNone(
            self.group(b, "OWNER_GROUP", "a4", grp="GRP_NO"))

    def test_send_image_official_api(self):
        calls = []

        def fake_post(url, headers, payload):
            calls.append((url, payload))
            if url.endswith("/files"):
                return 200, json.dumps({"file_info": "FI123"})
            return 200, "{}"

        class FakeTM:
            def token(self):
                return "tok"

        sender = qqbot.Sender(FakeTM(), http_post=fake_post)
        r = sender.send_image("group", "GRP", "m1",
                              image_url="https://example.com/a.png",
                              key="img1")
        self.assertTrue(r["ok"])
        self.assertTrue(calls[0][0].endswith("/v2/groups/GRP/files"))
        self.assertEqual(calls[0][1]["file_type"], 1)
        self.assertEqual(calls[1][1]["msg_type"], 7)
        self.assertEqual(calls[1][1]["media"]["file_info"], "FI123")
        # 幂等：同 key 不重发
        r2 = sender.send_image("group", "GRP", "m1",
                               image_url="https://example.com/a.png",
                               key="img1")
        self.assertEqual(r2["error"], "SEND_ALREADY_SENT")
        self.assertEqual(len(calls), 2)

    def _voice_sender(self, calls):
        def fake_post(url, headers, payload):
            calls.append((url, payload))
            if url.endswith("/files"):
                return 200, json.dumps({"file_info": "FI_VOICE"})
            return 200, "{}"

        class FakeTM:
            def token(self):
                return "tok"

        return qqbot.Sender(FakeTM(), http_post=fake_post)

    def test_send_voice_passive_and_proactive(self):
        qqbot.save_config(make_cfg())
        calls = []
        sender = self._voice_sender(calls)
        r = sender.send_voice("group", "GRP", "m1",
                              voice_url="https://example.com/a.mp3",
                              key="voice1")
        self.assertTrue(r["ok"])
        self.assertEqual(calls[0][1]["file_type"], 3)
        self.assertEqual(calls[1][1]["msg_type"], 7)
        self.assertEqual(calls[1][1]["msg_id"], "m1")
        # 主动发送不带 msg_id/msg_seq
        r2 = sender.send_voice("group", "GRP",
                               voice_url="https://example.com/a.mp3",
                               key="voice2", proactive=True)
        self.assertTrue(r2["ok"])
        self.assertNotIn("msg_id", calls[3][1])
        self.assertNotIn("msg_seq", calls[3][1])
        # 被动缺 msg_id 拒绝
        r3 = sender.send_voice("group", "GRP",
                               voice_url="https://example.com/a.mp3")
        self.assertFalse(r3["ok"])

    def test_send_voice_disabled_and_bad_ext(self):
        calls = []
        sender = self._voice_sender(calls)
        qqbot.save_config(make_cfg(voice_reply_enabled=False))
        try:
            r = sender.send_voice("c2c", "U1", "m1",
                                  voice_url="https://example.com/a.mp3")
            self.assertFalse(r["ok"])
            self.assertEqual(calls, [])
        finally:
            qqbot.save_config(make_cfg())
        bad = Path(TMP) / "data" / "note.txt"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_bytes(b"hello")
        r2 = sender.send_voice("c2c", "U1", "m1", voice_path=str(bad))
        self.assertFalse(r2["ok"])
        self.assertIn("mp3", r2["error"])

    def test_send_video_oversize_auto_compress(self):
        # 本地文件超 10MB：自动压缩后发压缩版，临时文件用完删除
        big = Path(TMP) / "data" / "big.mp4"
        big.parent.mkdir(parents=True, exist_ok=True)
        with open(big, "wb") as f:
            f.seek(qqbot.SEND_VIDEO_MAX_BYTES)  # 稀疏文件，刚超上限
            f.write(b"x")
        small = Path(TMP) / "data" / "small.mp4"
        small.write_bytes(b"\x00" * 1024)
        calls = []

        def fake_post(url, headers, payload):
            calls.append((url, payload))
            if url.endswith("/files"):
                return 200, json.dumps({"file_info": "FI_VID"})
            return 200, "{}"

        class FakeTM:
            def token(self):
                return "tok"
        orig = qqbot.compress_video_for_send
        qqbot.compress_video_for_send = lambda path: (str(small), "")
        try:
            sender = qqbot.Sender(FakeTM(), http_post=fake_post)
            r = sender.send_video("c2c", "USER1", "m10",
                                  video_path=str(big), key="vid2")
        finally:
            qqbot.compress_video_for_send = orig
        self.assertTrue(r["ok"], r)
        import base64 as b64
        self.assertEqual(len(b64.b64decode(calls[0][1]["file_data"])), 1024)
        self.assertFalse(small.exists())  # 临时压缩文件已清理

    def _send_video_calls(self, session, big_name, key, note_status=200):
        big = Path(TMP) / "data" / big_name
        big.parent.mkdir(parents=True, exist_ok=True)
        with open(big, "wb") as f:
            f.seek(qqbot.SEND_VIDEO_MAX_BYTES)
            f.write(b"x")
        small = Path(TMP) / "data" / (big_name + ".small.mp4")
        small.write_bytes(b"\x00" * 1024)
        calls = []

        def fake_post(url, headers, payload):
            calls.append((url, payload))
            if url.endswith("/files"):
                return 200, json.dumps({"file_info": "FI_VID"})
            if payload.get("msg_type") == 0:  # 压缩说明文字
                return note_status, "{}" if note_status < 400 else "err"
            return 200, "{}"

        class FakeTM:
            def token(self):
                return "tok"
        orig = qqbot.compress_video_for_send
        qqbot.compress_video_for_send = lambda path: (str(small), "")
        try:
            sender = qqbot.Sender(FakeTM(), http_post=fake_post)
            r = sender.send_video(session, "TO1", "m-note",
                                  video_path=str(big), key=key)
        finally:
            qqbot.compress_video_for_send = orig
        return r, calls

    def test_send_video_compressed_sends_note(self):
        # 压缩后发出：紧接着一条文字说明原因，私聊群聊都发
        for session, key in (("c2c", "vid-note1"), ("group", "vid-note2")):
            r, calls = self._send_video_calls(
                session, f"big-note-{session}.mp4", key)
            self.assertTrue(r["ok"], r)
            notes = [p for _, p in calls if p.get("msg_type") == 0]
            self.assertEqual(len(notes), 1, calls)
            self.assertIn("超过 QQ 官方接口约 10MB 上限", notes[0]["content"])
            self.assertIn("已自动压缩后发送", notes[0]["content"])
            self.assertIn("10.0MB", notes[0]["content"])

    def test_send_video_uncompressed_no_note(self):
        small = Path(TMP) / "data" / "plain.mp4"
        small.parent.mkdir(parents=True, exist_ok=True)
        small.write_bytes(b"\x00" * 1024)
        calls = []

        def fake_post(url, headers, payload):
            calls.append((url, payload))
            if url.endswith("/files"):
                return 200, json.dumps({"file_info": "FI_VID"})
            return 200, "{}"

        class FakeTM:
            def token(self):
                return "tok"
        sender = qqbot.Sender(FakeTM(), http_post=fake_post)
        r = sender.send_video("c2c", "USER1", "m-plain",
                              video_path=str(small), key="vid-plain")
        self.assertTrue(r["ok"], r)
        self.assertEqual(
            [p for _, p in calls if p.get("msg_type") == 0], [])

    def test_send_video_note_failure_video_still_ok(self):
        # 说明发送失败不影响视频已发
        r, calls = self._send_video_calls(
            "c2c", "big-note-fail.mp4", "vid-note3", note_status=500)
        self.assertTrue(r["ok"], r)

    def test_send_video_compress_failure_clear_error(self):
        big = Path(TMP) / "data" / "big2.mp4"
        big.parent.mkdir(parents=True, exist_ok=True)
        with open(big, "wb") as f:
            f.seek(qqbot.SEND_VIDEO_MAX_BYTES)
            f.write(b"x")

        class FakeTM:
            def token(self):
                return "tok"
        orig = qqbot.compress_video_for_send
        qqbot.compress_video_for_send = lambda path: (
            "", "视频自动压缩失败（test），请手动压到 10MB 内再发")
        try:
            sender = qqbot.Sender(
                FakeTM(), http_post=lambda *a: (200, "{}"))
            r = sender.send_video("c2c", "USER1", "m11",
                                  video_path=str(big), key="vid3")
        finally:
            qqbot.compress_video_for_send = orig
        self.assertFalse(r["ok"])
        self.assertIn("自动压缩失败", r["error"])
        self.assertIn("10MB", r["error"])

    def test_compress_video_for_send_720(self):
        seen = []

        class R:
            returncode = 0
            stderr = ""

        def fake_run(cmd):
            seen.append(cmd)
            Path(cmd[-1]).write_bytes(b"\x00" * 2048)
            return R()
        src = Path(TMP) / "data" / "src.mp4"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_bytes(b"x")
        tmp, err = qqbot.compress_video_for_send(str(src), runner=fake_run)
        self.assertEqual(err, "")
        self.assertTrue(Path(tmp).is_file())
        self.assertIn("scale='min(720,iw)':-2", seen[0])
        Path(tmp).unlink()


class TestGuestImageQuota(unittest.TestCase):
    def test_quota_per_user_and_total(self):
        clock = FakeClock()
        cfg = make_cfg(guest_image_daily_limit=2,
                       guest_image_daily_total_limit=3)
        gate = qqbot.Gatekeeper(cfg, clock=clock)
        gate._state_path = Path(TMP) / "data" / "gate-img.json"
        self.assertEqual(gate.guest_image_quota("G1", 4), 2)
        self.assertEqual(gate.guest_image_quota("G1", 1), 0)
        self.assertEqual(gate.guest_image_quota("G2", 4), 1)
        self.assertEqual(gate.guest_image_quota("G3", 1), 0)

    def test_quota_zero_unlimited(self):
        cfg = make_cfg(guest_image_daily_limit=0,
                       guest_image_daily_total_limit=0)
        gate = qqbot.Gatekeeper(cfg, clock=FakeClock())
        gate._state_path = Path(TMP) / "data" / "gate-img2.json"
        self.assertEqual(gate.guest_image_quota("G1", 4), 4)


class TestDaemonHardening(unittest.TestCase):
    """心跳过期杀进程重拉 + cmdline 防误杀（网关超时不在单测范围）。"""

    def test_stale判定(self):
        s = qqbot.HEARTBEAT_STALE_SECS
        self.assertTrue(qqbot._daemon_stale(s, s))
        self.assertTrue(qqbot._daemon_stale(s + 600, s + 600))
        self.assertFalse(qqbot._daemon_stale(s - 1, s + 600))  # 心跳还新鲜
        self.assertFalse(qqbot._daemon_stale(s + 600, 10))     # 刚拉起窗口
        self.assertFalse(qqbot._daemon_stale(s + 600, None))   # 年龄不明不杀
        self.assertFalse(qqbot._daemon_stale(-1, s + 600))     # 无心跳文件

    def test_cmdline识别(self):
        self.assertTrue(qqbot._cmdline_is_daemon(
            "/x/venv/bin/python\0/home/u/qq-bridge/code/qqbot.py\0daemon\0"))
        self.assertTrue(qqbot._cmdline_is_daemon(
            "bash\0/home/u/qq-bridge/run-qq.sh\0daemon\0"))
        self.assertFalse(qqbot._cmdline_is_daemon("sleep\030\0"))
        self.assertFalse(qqbot._cmdline_is_daemon(
            "python\0qqbot.py\0send\0"))  # 非 daemon 子命令不算

    def _spawn_fake_daemon(self):
        import subprocess as sp
        proc = sp.Popen([sys.executable, "-c",
                         "import time; time.sleep(60)",
                         "qqbot.py", "daemon"])
        qqbot._ensure_dirs()
        (qqbot.DATA / "daemon.pid").write_text(f"{proc.pid}\n")
        return proc

    def test_心跳新鲜不杀(self):
        proc = self._spawn_fake_daemon()
        try:
            (qqbot.DATA / "daemon-heartbeat").touch()
            self.assertEqual(qqbot.cmd_daemon_start(None), 0)
            self.assertTrue(qqbot._pid_alive(proc.pid))
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    def test_心跳过期杀掉重拉(self):
        proc = self._spawn_fake_daemon()
        hb = qqbot.DATA / "daemon-heartbeat"
        hb.touch()
        old = time.time() - qqbot.HEARTBEAT_STALE_SECS - 600
        os.utime(hb, (old, old))
        orig_age, orig_popen = qqbot._pid_age_secs, qqbot.subprocess.Popen
        qqbot._pid_age_secs = lambda pid: qqbot.HEARTBEAT_STALE_SECS + 600

        class FakeProc:
            pid = 999999
        qqbot.subprocess.Popen = lambda *a, **k: FakeProc()
        try:
            self.assertEqual(qqbot.cmd_daemon_start(None), 0)
            proc.wait(timeout=5)  # 假死进程已被杀
            self.assertFalse(qqbot._pid_alive(proc.pid))
            self.assertEqual(
                (qqbot.DATA / "daemon.pid").read_text().strip(), "999999")
        finally:
            qqbot._pid_age_secs = orig_age
            qqbot.subprocess.Popen = orig_popen
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)


class TestVideos(unittest.TestCase):
    MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 100

    def setUp(self):
        self.clock = FakeClock()
        self.queue = qqbot.PendingQueue(
            Path(TMP) / "state" / f"pending-{self.id()}.json")

    def make_bridge(self, **over):
        cfg = make_cfg(owner_c2c_openid="OWNER_C2C",
                       owner_group_openids=["OWNER_GROUP"], **over)
        return qqbot.Bridge(
            cfg, queue=self.queue, clock=self.clock,
            video_fetcher=lambda u: self.MP4,
            seen_store=qqbot.SeenStore(
                Path(TMP) / "data" / f"seen-{self.id()}.json",
                clock=self.clock))

    def test_extract_video_and_quoted(self):
        atts = qqbot.extract_video_attachments({
            "attachments": [{"url": "https://x/a.mp4",
                             "content_type": "video/mp4"},
                            {"url": "https://x/b.png",
                             "content_type": "image/png"}],
            "msg_elements": [{"message_type": 103, "attachments": [
                {"url": "https://x/c.mov", "filename": "c.mov"}]}]})
        self.assertEqual([a["url"] for a in atts],
                         ["https://x/a.mp4", "https://x/c.mov"])

    def test_owner_video_queued_with_frames(self):
        orig = qqbot.extract_video_frames
        qqbot.extract_video_frames = lambda p: {
            "frames": [p + ".f1.jpg"], "audio": p + ".mp3", "duration": 12}
        try:
            b = self.make_bridge()
            entry = b.handle_event("C2C_MESSAGE_CREATE", {
                "id": "v1", "content": "看看这个",
                "author": {"user_openid": "OWNER_C2C"},
                "attachments": [{"url": "https://x/a.mp4",
                                 "content_type": "video/mp4"}]})
        finally:
            qqbot.extract_video_frames = orig
        self.assertEqual(len(entry["videos"]), 1)
        self.assertEqual(entry["videos"][0]["duration"], 12)
        self.assertTrue(entry["videos"][0]["frames"])
        path = Path(entry["videos"][0]["path"])
        self.assertTrue(path.is_file())
        self.assertEqual(oct(path.stat().st_mode)[-3:], "600")
        self.assertEqual(oct(path.parent.stat().st_mode)[-3:], "700")

    def test_guest_video_default_off(self):
        calls = []
        b = self.make_bridge()
        b._video_fetcher = lambda u: calls.append(u) or self.MP4
        entry = b.handle_event("GROUP_AT_MESSAGE_CREATE", {
            "id": "v2", "content": "看视频", "group_openid": "GRP",
            "author": {"member_openid": "GUEST_V"},
            "attachments": [{"url": "https://x/a.mp4",
                             "content_type": "video/mp4"}]})
        self.assertEqual(calls, [])
        self.assertEqual(entry["videos"], [])
        self.assertIn("视频理解未开启", entry["content"])

    def test_guest_video_quota(self):
        gate = qqbot.Gatekeeper(make_cfg(), clock=self.clock)
        gate._state_path = Path(TMP) / "data" / "gate-vid.json"
        self.assertEqual(gate.guest_video_quota("G1", 2), 2)
        self.assertEqual(gate.guest_video_quota("G1", 1), 0)
        self.assertEqual(gate.guest_video_quota("G2", 2), 2)
        self.assertEqual(gate.guest_video_quota("G3", 2), 1)  # 全体 5
        self.assertEqual(gate.guest_video_quota("G4", 1), 0)

    def test_video_download_fail_relay_url(self):
        def boom(url):
            raise qqbot.ImageFetchError("proxy:timeout")
        b = self.make_bridge()
        b._video_fetcher = boom
        entry = b.handle_event("C2C_MESSAGE_CREATE", {
            "id": "v3", "content": "",
            "author": {"user_openid": "OWNER_C2C"},
            "attachments": [{"url": "https://x/a.mp4",
                             "content_type": "video/mp4"}]})
        self.assertEqual(entry["video_urls"], ["https://x/a.mp4"])
        self.assertIn("主聊天接力", entry["content"])

    def test_extract_frames_real_ffmpeg(self):
        import shutil
        import subprocess as sp
        if not shutil.which("ffmpeg"):
            self.skipTest("no ffmpeg")
        src = Path(TMP) / "data" / "sample.mp4"
        src.parent.mkdir(parents=True, exist_ok=True)
        sp.run(["ffmpeg", "-y", "-f", "lavfi",
                "-i", "testsrc=duration=4:size=128x96:rate=10",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                "-shortest", str(src)], capture_output=True, timeout=60)
        info = qqbot.extract_video_frames(str(src))
        self.assertGreaterEqual(len(info["frames"]), 2)
        self.assertLessEqual(len(info["frames"]), 6)
        self.assertTrue(info["audio"].endswith(".mp3"))
        self.assertTrue(Path(info["audio"]).is_file())

    def test_send_video_official_api(self):
        calls = []

        def fake_post(url, headers, payload):
            calls.append((url, payload))
            if url.endswith("/files"):
                return 200, json.dumps({"file_info": "FI_VID"})
            return 200, "{}"

        class FakeTM:
            def token(self):
                return "tok"
        sender = qqbot.Sender(FakeTM(), http_post=fake_post)
        r = sender.send_video("c2c", "USER1", "m9",
                              video_url="https://example.com/a.mp4",
                              key="vid1")
        self.assertTrue(r["ok"])
        self.assertEqual(calls[0][1]["file_type"], 2)
        self.assertEqual(calls[1][1]["msg_type"], 7)
        r2 = sender.send_video("c2c", "USER1", "m9",
                               video_url="https://example.com/a.mp4",
                               key="vid1")
        self.assertEqual(r2["error"], "SEND_ALREADY_SENT")


class TestAutoApply(unittest.TestCase):
    def test_defaults_off_interval_3(self):
        self.assertFalse(qqbot.DEFAULT_CONFIG["auto_apply_enabled"])
        self.assertEqual(qqbot.DEFAULT_CONFIG["auto_apply_interval_min"], 3)

    def test_merge_staged_whitelist(self):
        cfg = make_cfg(owner_c2c_openid="OWNER1")
        out = qqbot.merge_staged_settings(cfg, {
            "auto_apply_enabled": True, "auto_apply_interval_min": 10,
            "group_enabled": False, "guest_cooldown_secs": 30,
            "group_allowlist": [" G1 ", "G1", ""],
            "owner_c2c_openid": "HACKER", "unknown_future_key": 1})
        self.assertTrue(out["auto_apply_enabled"])
        self.assertEqual(out["auto_apply_interval_min"], 10)
        self.assertFalse(out["group_enabled"])
        self.assertEqual(out["group_allowlist"], ["G1"])
        # owner 绑定永不经暂存改动，未知键忽略
        self.assertEqual(out["owner_c2c_openid"], "OWNER1")
        self.assertNotIn("unknown_future_key", out)

    def test_merge_staged_rejects_bad(self):
        cfg = make_cfg()
        for bad in ({"auto_apply_enabled": "yes"},
                    {"auto_apply_interval_min": 0},
                    {"auto_apply_interval_min": 61},
                    {"auto_apply_interval_min": True},
                    {"guest_daily_limit": 0},
                    {"group_allowlist": "G1"},
                    {"ping_reply": 123}):
            with self.assertRaises(ValueError, msg=str(bad)):
                qqbot.merge_staged_settings(cfg, bad)
        with self.assertRaises(ValueError):
            qqbot.merge_staged_settings(cfg, ["not-a-dict"])


class TestFiles(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.queue = qqbot.PendingQueue(
            Path(TMP) / "state" / f"pending-{self.id()}.json")

    def _bridge(self, **over):
        cfg = make_cfg(owner_c2c_openid="OWNER_C2C",
                       owner_group_openids=["OWNER_GROUP"], **over)
        return qqbot.Bridge(
            cfg, queue=self.queue, clock=self.clock,
            file_fetcher=lambda u: b"PK\x03\x04fake-zip",
            seen_store=qqbot.SeenStore(
                Path(TMP) / "data" / f"seen-{self.id()}-{len(over)}.json",
                clock=self.clock))

    def test_send_file_official_api(self):
        qqbot.save_config(make_cfg())
        calls = []

        def fake_post(url, headers, payload):
            calls.append((url, payload))
            if url.endswith("/files"):
                return 200, json.dumps({"file_info": "FI_FILE"})
            return 200, "{}"

        class FakeTM:
            def token(self):
                return "tok"

        local = Path(TMP) / "data" / "mod-1.0.jar"
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"jar-bytes")
        sender = qqbot.Sender(FakeTM(), http_post=fake_post)
        r = sender.send_file("c2c", "U1", "m1", file_path=str(local),
                             key="file1")
        self.assertTrue(r["ok"], r)
        self.assertTrue(calls[0][0].endswith("/v2/users/U1/files"))
        self.assertEqual(calls[0][1]["file_type"], 4)
        self.assertEqual(calls[0][1]["file_name"], "mod-1.0.jar")
        self.assertEqual(calls[1][1]["msg_type"], 7)
        self.assertEqual(calls[1][1]["media"]["file_info"], "FI_FILE")
        r2 = sender.send_file("c2c", "U1", "m1", file_path=str(local),
                              key="file1")
        self.assertEqual(r2["error"], "SEND_ALREADY_SENT")
        self.assertEqual(len(calls), 2)
        # 被动缺 msg_id / 文件不存在都拒绝，不发请求
        self.assertFalse(sender.send_file(
            "c2c", "U1", file_path=str(local))["ok"])
        self.assertFalse(sender.send_file(
            "c2c", "U1", "m2", file_path="/nope/x.zip")["ok"])
        self.assertEqual(len(calls), 2)

    def test_owner_file_downloaded_and_queued(self):
        b = self._bridge()
        e = b.handle_event("C2C_MESSAGE_CREATE", {
            "id": "f1", "content": "帮我看看这个",
            "author": {"user_openid": "OWNER_C2C"},
            "attachments": [{
                "content_type": "application/zip",
                "filename": "recruit-1.3.17.zip",
                "url": "https://example.com/recruit.zip"}],
            "timestamp": "2026-12-31T00:20:00+08:00"})
        self.assertEqual(len(e["files"]), 1)
        self.assertEqual(e["files"][0]["filename"], "recruit-1.3.17.zip")
        self.assertTrue(Path(e["files"][0]["path"]).is_file())
        self.assertIn("[文件: recruit-1.3.17.zip", e["content"])
        self.assertEqual(e["images"], [])  # zip 不误当图片

    def test_guest_file_not_downloaded_by_default(self):
        b = self._bridge()
        e = b.handle_event("GROUP_AT_MESSAGE_CREATE", {
            "id": "f2", "content": "@Muse 看文件", "group_openid": "GRP1",
            "author": {"member_openid": "GUEST_FILE1"},
            "attachments": [{
                "content_type": "application/pdf",
                "filename": "doc.pdf",
                "url": "https://example.com/doc.pdf"}],
            "timestamp": "2026-12-31T00:20:00+08:00"})
        self.assertEqual(e["files"], [])
        self.assertIn("收文件未开启", e["content"])
