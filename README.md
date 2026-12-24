# Muse QQ 桥 / Muse QQ Bridge（V1.1）

把 Muse 接入 QQ 官方机器人：私聊 + 群聊 @ 都能用，权限分级写死在桥里（主人全权限、群友只能闲聊答疑、陌生人私聊忽略）。桥常驻在 Muse 云端，不需要自己的服务器，也无需网络代理。

Connect Muse to a QQ official bot: private chat and group @ both work, with permission grading enforced in the bridge (owner has full access, group members can only chat/Q&A, stranger DMs are ignored). The bridge runs on Muse's cloud machine — no server of your own needed, and no network proxy required.

## 一句话安装 / One-line install

把本仓库链接发给你的 Muse，说一句：**“装这个”**。Muse 会照 [`SKILL.md`](SKILL.md) 的部署说明书自动完成：审查代码 → 建环境跑测试 → **自动创建控制台空间**（录密钥、看状态、改权限）→ 启动桥 → 装消息唤醒与看门狗 → 陪你完成首次绑定和四项实测。你只需在 QQ 开放平台建一个机器人、在控制台录密钥、私聊和群里各发一条测试消息。

Send this repo's link to your Muse and say **"install this"**. Muse follows [`SKILL.md`](SKILL.md) to deploy automatically: audit the code, set up and test, **auto-create a console Space** (secret entry, status, permission settings), start the bridge, install the wake-up hook and watchdog, and walk you through first binding and end-to-end tests. You only create a bot on the QQ open platform, enter the secret in the console, and send one test message in private chat and one in the group.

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

- AppSecret 经控制台空间加密暂存、由 Muse 搬运落盘，全程不进聊天、不回显；或用 `init-secret` 本机不回显录入。
- AppSecret 与解密密钥同机分开存储（均 0600）：防单文件泄露/误发/进备份，不防整机攻破。泄露时在 QQ 开放平台重置 AppSecret 后重新录入。
- 控制台空间所有 action 主人限定；空间后端沙箱隔离、读不到桥目录，状态/日志由 Muse 搬运，配置改动走暂存由 Muse 执行并重启桥。
- 新发送者/主人绑定只在主聊天由用户批准，永不在 QQ 内批准。

The AppSecret is entered via the console Space (encrypted staging, moved by Muse) or `init-secret` locally — never sent in chat. Secret and decryption key are stored separately (0600); this protects against a lone file leaking, not full machine compromise. Reset the AppSecret on the QQ open platform if it ever leaks.

## 已知限制 / Limitations

- 图片识图：私聊发图、群里 @ 带图、引用图片消息 @ 机器人，桥会把图片下载到云端本地 data/images/（目录 0700、文件 0600，单图限 10MB、只收 jpg/png/gif/webp、单条最多 4 张，保留 7 天且最多 200 张自动清理），入队消息带 images 本地路径，worker 读图后文字回复。群友也能发图识图答疑，权限与冷却/每日上限和文字一样；陌生人私聊的图片不下载。若本地下载失败（如 QQ 图片 CDN 从云端出口不可达），入队消息改带 image_urls 签名链接，worker 用实时浏览器 browser.browse 打开看图并返回描述/图中文字后回复（链接只传给浏览器任务，不外发、不写日志；实时浏览器较重，只在下载失败时用、一条消息一个任务，群友限额照旧；不要用 browser.open 文本抓取，拿不到图片二进制）。文件/语音未做。
- Image understanding: send an image in private chat, @ the bot with an image in a group, or quote an image message and @ the bot. Images are downloaded to local data/images/ (0700/0600, max 10MB each, jpg/png/gif/webp only, up to 4 per message, auto-cleaned after 7 days / 200 files); queued messages carry local `images` paths for the worker to read. Guests may send images too, under the same restrictions and rate limits as text. If local download fails (e.g. QQ's image CDN is unreachable from the cloud egress), queued messages carry signed `image_urls` instead and the worker opens them with the live browser (`browser.browse`) to get a description/OCR text before replying; links go only to that browser task, never logged or shared, and the heavier live browser is used only on download failure, one task per message. Do not use `browser.open` text fetching for images. Files/voice are not supported.
- 被动回复窗口：单聊/群聊 60 分钟（单聊每条可回 4 次、群聊默认 5 次、群主管理员 50 次）；冷启动约 1 分钟在窗口内。
- 群消息权限：在 QQ 开放平台把「群聊消息」设为获取群内全部消息后，非 @ 消息只存最近 50 条上下文、不回复不唤醒，有人 @ 时附带最近 10 条，机器人能接上话题（全部消息档下 @ 也走 GROUP_MESSAGE_CREATE，桥靠机器人自身 id 识别 @ 并正常入队）；保持默认档则只收到 @ 消息。
- 恢复提醒：断线恢复且消息可能丢失时主动私聊主人，控制台可关。
- Passive-reply window: 60 minutes. With the "all group messages" permission on the QQ open platform, non-@ messages are kept as recent context only (no reply, no wake-up); the last 10 are attached when someone @s the bot. A recovery notice DMs the owner after an outage that may have dropped messages (toggleable in the console).
- 长文本按 1500 字分段；分段每段占一次被动回复次数。
- 去重为内存 1 小时窗口；daemon 重启后网关重投的旧消息可能重复入队，靠 send 幂等键防重复回复。
- 网关连接可能掉线，桥有自动重连 + 30 秒看门狗；掉线期间的消息 QQ 不一定补投，没回就重发。
- config.json 改动需重启 daemon 生效。
