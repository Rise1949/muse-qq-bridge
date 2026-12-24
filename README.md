# Muse QQ 桥 / Muse QQ Bridge（V1.2）

把 Muse 接入 QQ 官方机器人：私聊 + 群聊 @ 都能用，权限分级写死在桥里（主人全权限、群友只能闲聊答疑、陌生人私聊忽略）。桥常驻在 Muse 云端，不需要自己的服务器，也无需网络代理。

Connect Muse to a QQ official bot: private chat and group @ both work, with permission grading enforced in the bridge (owner has full access, group members can only chat/Q&A, stranger DMs are ignored). The bridge runs on Muse's cloud machine — no server of your own needed, and no network proxy required.

## 一句话安装 / One-line install

把本仓库链接发给你的 Muse，说一句：**“装这个”**。Muse 会照 [`SKILL.md`](SKILL.md) 的部署说明书自动完成：审查代码 → 建环境跑测试 → **按你选择创建控制台空间**（可选；录密钥、看状态、改权限，不建则密钥走安全录入、设置在主聊天改）→ 启动桥 → 装消息唤醒与看门狗 → 陪你完成首次绑定和四项实测。你只需在 QQ 开放平台建一个机器人、录密钥、私聊和群里各发一条测试消息。

Send this repo's link to your Muse and say **"install this"**. Muse follows [`SKILL.md`](SKILL.md) to deploy automatically: audit the code, set up and test, **optionally create a console Space** (secret entry, status, permission settings; skip it and use secure secret entry + main-chat settings instead), start the bridge, install the wake-up hook and watchdog, and walk you through first binding and end-to-end tests. You only create a bot on the QQ open platform, enter the secret, and send one test message in private chat and one in the group.

## 目录 / Layout

- `SKILL.md` — 自动部署说明书（写给 Muse）/ deployment playbook for Muse
- `code/qqbot.py` — 桥程序（daemon / send / init-secret / health）
- `console/` — 控制台空间规格与后端参考实现 / console Space spec and reference backend
- `hook-scripts/` — qq-watch.sh（5 秒查队列）、qq-maintenance.sh（30 秒看门狗）、两份 hook 定义
- `tests/test_qqbot.py` — mock 测试（假数据，不连网）
- `run-qq.sh` — 统一入口（自有 venv）
- `data/`（部署后生成，0700）— secret.enc（AES-256-GCM 密文）、.key（解密密钥，与密文分开存）、config.json、状态与日志；文件均 0600。**绝不上传 data/ 和 venv/**

## 权限 / Permissions

- 主人（config.json 的 owner_c2c_openid / owner_group_openids）：全权限
- 群友 @：role=guest、restricted=true，只能闲聊答疑；每人冷却 60 秒、每人每日 20 条、全体每日 100 条（config 可调，控制台可改），超限静默丢弃
- 群聊开关 `group_enabled`：关掉后仅私聊，群 @ 一律忽略（主人群聊也忽略）
- 陌生人私聊：忽略不入队，只把 openid 记入 data/unknown-senders.log
- 主人自动绑定默认关闭（auto_bind_first_c2c=false），防陌生人抢绑

Owner: full access. Group members: restricted chat/Q&A only, with cooldown and daily caps (adjustable in config / console). `group_enabled=false` makes it private-chat only. Stranger DMs are ignored. Owner auto-binding is off by default.

## 手动安装 / Manual install

1. 建 venv：`python3 -m venv ~/workspace/qq-bridge/venv && venv/bin/pip install -r requirements.txt`，跑测试 `venv/bin/python -m unittest discover tests`
2. 凭证初始化：`run-qq.sh init-secret` 填 AppID/AppSecret（不回显，直接 AES 加密落盘）。**不要把密钥发聊天。**
3. 启动 daemon：`run-qq.sh daemon-start`，`run-qq.sh health` 确认 connected。
4. 首次绑定主人：用 QQ 私聊新机器人发一条消息 → 读 data/unknown-senders.log 核对 openid → 填入 data/config.json 的 owner_c2c_openid；再在群里 @ 机器人一次，核对 member_openid 填入 owner_group_openids（私聊与群聊是两个 ID 空间，都要填）。重启 daemon 生效（config 启动时加载）。
5. 启用 hook：复制 hook-scripts/qq-watch.sh → ~/hooks/scripts/qq-bridge-watch.sh、qq-maintenance.sh → ~/hooks/scripts/qq-bridge-maintenance.sh，按两份 .hook.json创建 hook 并启用（5 秒查队列唤醒、30 秒看门狗；本地脚本轮询，无消息零额度）。
6. 实测顺序：主人私聊 → 主人群 @ → 群友 @（确认受限）→ 陌生人私聊（确认无反应）→ 大群正式使用。用户在 QQ 里确认收到回复才算装完。

## 安全说明 / Security

- AppSecret 经控制台空间（可选）加密暂存、由 Muse 搬运落盘，或走 Muse 安全录入 / `init-secret` 本机不回显录入，全程不进聊天、不回显。识图开关：`image_enabled`（默认开，关=不下载不接力）、`guest_image_enabled`（默认开，关=仅主人识图），控制台或主聊天可改。
- AppSecret 与解密密钥同机分开存储（均 0600）：防单文件泄露/误发/进备份，不防整机攻破。泄露时在 QQ 开放平台重置 AppSecret 后重新录入。
- 控制台空间所有 action 主人限定；空间后端沙箱隔离、读不到桥目录，状态/日志由 Muse 搬运，配置改动走暂存由 Muse 执行并重启桥。
- 新发送者/主人绑定只在主聊天由用户批准，永不在 QQ 内批准。

The AppSecret is entered via the optional console Space (encrypted staging, moved by Muse), Muse's secure entry flow, or `init-secret` locally — never sent in chat. Secret and decryption key are stored separately (0600); this protects against a lone file leaking, not full machine compromise. Reset the AppSecret on the QQ open platform if it ever leaks.

## 图片识图故障排查 / Image troubleshooting（V1.2 实测结论）

图片没被看到时，按下面顺序对（均为 2026-12-24 实测）：

1. **发法**：私聊直接发图即可，不用引用、不用 @。群聊才需要图和 @ 在同一条消息里，或引用图片消息再 @ 机器人；群里先发图、再单独 @ 问是两条消息，发图那条没 @ 只会被当群聊上下文存文字，图不会下载，机器人看不到。
2. **全量群消息档吞 @**：开放平台「群聊消息」选「获取群内全部消息」后，@ 机器人的消息也只以 `GROUP_MESSAGE_CREATE` 到达，不再单独发 `GROUP_AT_MESSAGE_CREATE`。桥靠 `mentions[].is_you/bot` 标记（辅以正文 `<@机器人id>`）识别 @ 并正常入队，非 @ 的只记最近 50 条上下文、不回复不唤醒。若 @ 消息只出现在群上下文里没入队，就是这一步没识别。
3. **引用图片的附件位置**：被引图片的 attachments 在 `msg_elements` 的嵌套层里（引用元素 message_type=103，还可能走 `parallel_message` 或图片卡片 `ark_data.fields.preview`），只扫顶层一层会漏。桥已改为递归提取，附件 URL 兼容 `url/download_url/file_url/media_url`。
4. **图片 CDN 下不下来**：QQ 图片域名 `multimedia.nt.qq.com.cn` 从 Muse 云端 shell 出口不可达（代理 CONNECT 后挂起、直连超时；同出口 `api.sgroup.qq.com` 正常），QQ 官方也没有带 access_token 的附件下载接口，附件 URL 本身就是下载地址。`browser.open` 是文本抓取，拿不到图片二进制；hook worker 里也没有实时浏览器 `browser.browse`。这三条路都实测不通，不要再试。
5. **解决办法（主聊天接力）**：本地下载失败时入队消息改带 `image_urls` 签名链接，worker 不在 QQ 回复失败，在 summary 里附【待主聊天接力看图】块；主聊天用实时浏览器 `browser.browse` 打开图片看描述和图中文字，再用 `run-qq.sh send` 被动回复原消息。首次打开该域名会弹审核卡：已有的 `qq.com` 长期网络放行（含 `**.qq.com`）覆盖不到 QQ 图片域名 `multimedia.nt.qq.com.cn`（属 `qq.com.cn`），所以第一次访问要单独批准；选「始终允许」后不再弹，若选临时允许约 24 小时过期会再弹。签名链接只出现在内部 summary 和浏览器任务里，不写日志、不外发、不贴进回复。本地下载若将来恢复（出口放行），自动走本地读图，接力自然退役。
6. **群友发图**：可以，识别与接力同主人；冷却 60 秒/人、每人每日 20 条、全体每日 100 条照旧计入，回复按 guest 受限规矩（只闲聊答疑、不透露私人信息）。陌生人私聊的图片不下载。

Image troubleshooting (verified 2026-12-24): (1) In a private chat, just send the image directly — no quoting or @ needed. In a group chat, the image and the @ must be in the same message, or quote the image message and @ the bot; sending an image first and @-ing in a separate message does not work, because the image message without an @ is stored as group context only and the image is never downloaded. (2) Under the "all group messages" permission, @ messages arrive only as `GROUP_MESSAGE_CREATE`; the bridge detects @ via `mentions[].is_you/bot` and queues them, while non-@ messages are context only. (3) Quoted-image attachments live in nested `msg_elements` (also `parallel_message` / ark preview) and are extracted recursively. (4) QQ's image CDN `multimedia.nt.qq.com.cn` is unreachable from the Muse cloud shell egress, there is no official token-based download API, `browser.open` text fetching cannot read image binaries, and the hook worker has no live browser. (5) Fix: on download failure the queued message carries signed `image_urls`; the worker hands a relay block to the main chat, which views the image with the live browser (`browser.browse`) and replies via `run-qq.sh send`. The first open of that domain shows an approval card: an existing long-term network allow rule for `qq.com` (including `**.qq.com`) does not cover QQ's image domain `multimedia.nt.qq.com.cn` (under `qq.com.cn`), so it needs its own approval; choose "always allow" to stop future prompts, while a temporary allow expires after about 24 hours and prompts again. Signed links stay in the internal summary/browser task only — never logged or shared. If local download recovers, local reading resumes automatically. (6) Guests may send images under the same rate limits and restrictions; stranger DM images are not downloaded.

## 已知限制 / Limitations

- 图片识图：私聊发图、群里 @ 带图、引用图片消息 @ 机器人，桥会把图片下载到云端本地 data/images/（目录 0700、文件 0600，单图限 10MB、只收 jpg/png/gif/webp、单条最多 4 张，保留 7 天且最多 200 张自动清理），入队消息带 images 本地路径，worker 读图后文字回复。群友也能发图识图答疑，权限与冷却/每日上限和文字一样；陌生人私聊的图片不下载。若本地下载失败（如 QQ 图片 CDN 从云端出口不可达），入队消息改带 image_urls 签名链接，走主聊天接力：hook worker 没有实时浏览器、browser.open 文本抓取也拿不到图片，worker 不在 QQ 回复失败，而在 summary 里附【待主聊天接力看图】块（session_type、to、msg_id、role、restricted、用户原话、image_urls；签名链接只出现在内部 summary，不写日志、不外发）。主聊天收到接力块后立刻用实时浏览器 browser.browse 打开图片（只看图返回描述和图中文字，不点击/登录/下载/转发，链接不复述），再用 run-qq.sh send --session <c2c|group> --to <to> --msg-id <msg_id> --key <msg_id> 被动回复 QQ（原消息 60 分钟窗口内，尽快处理）；guest 图片同样接力，回复前按 guest 受限规矩只闲聊答疑、不透露主人私人信息。浏览器也打不开时，主聊天才在 QQ 如实回复图没打开、请重发。文件/语音未做。
- Image understanding: send an image in private chat, @ the bot with an image in a group, or quote an image message and @ the bot. Images are downloaded to local data/images/ (0700/0600, max 10MB each, jpg/png/gif/webp only, up to 4 per message, auto-cleaned after 7 days / 200 files); queued messages carry local `images` paths for the worker to read. Guests may send images too, under the same restrictions and rate limits as text. If local download fails (e.g. QQ's image CDN is unreachable from the cloud egress), queued messages carry signed `image_urls` and use main-chat relay: the hook worker has no live browser and `browser.open` text fetching cannot read images, so the worker does not reply with a failure in QQ; instead its summary carries a relay block (session_type, to, msg_id, role, restricted, original text, image_urls; signed links appear only in the internal summary, never logged or shared). The main chat then opens the images with the live browser (`browser.browse`, view-only description/OCR, no clicking/login/download/forwarding, links not repeated) and replies via `run-qq.sh send --session <c2c|group> --to <to> --msg-id <msg_id> --key <msg_id>` within the 60-minute passive-reply window. Guest images relay the same way, answered under guest restrictions (chat/Q&A only, no private information). Only if the browser also fails does the main chat reply in QQ that the image could not be opened. Files/voice are not supported.
- 被动回复窗口：单聊/群聊 60 分钟（单聊每条可回 4 次、群聊默认 5 次、群主管理员 50 次）；冷启动约 1 分钟在窗口内。
- 群消息权限：在 QQ 开放平台把「群聊消息」设为获取群内全部消息后，非 @ 消息只存最近 50 条上下文、不回复不唤醒，有人 @ 时附带最近 10 条，机器人能接上话题（全部消息档下 @ 也走 GROUP_MESSAGE_CREATE，桥靠机器人自身 id 识别 @ 并正常入队）；保持默认档则只收到 @ 消息。
- 恢复提醒：断线恢复且消息可能丢失时主动私聊主人，控制台可关。
- Passive-reply window: 60 minutes. With the "all group messages" permission on the QQ open platform, non-@ messages are kept as recent context only (no reply, no wake-up); the last 10 are attached when someone @s the bot. A recovery notice DMs the owner after an outage that may have dropped messages (toggleable in the console).
- 长文本按 1500 字分段；分段每段占一次被动回复次数。
- 去重为内存 1 小时窗口；daemon 重启后网关重投的旧消息可能重复入队，靠 send 幂等键防重复回复。
- 网关连接可能掉线，桥有自动重连 + 30 秒看门狗；掉线期间的消息 QQ 不一定补投，没回就重发。
- config.json 改动需重启 daemon 生效。
