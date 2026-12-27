# QQ 官方机器人桥（文字 + 图片识图 + 视频理解）

新建独立 QQ 官方机器人 ⇄ 本桥（Muse 云端常驻）⇄ pending 队列 ⇄ hook 唤醒 Muse。
私聊 + 群聊 @ 都支持。架构与队列格式照微信桥。

## 目录
- `code/qqbot.py` — 桥程序（daemon / send / init-secret / health）
- `data/`（0700）— secret.enc（AES-256-GCM 密文）、.key（解密密钥，与密文分开存）、config.json、状态与日志；文件均 0600
- `hook-scripts/` — qq-watch.sh（5 秒查队列）、qq-maintenance.sh（2 分钟看门狗）、两份 hook 定义草案（enabled=false，未启用）
- `tests/test_qqbot.py` — mock 测试（假数据，不连网）
- `run-qq.sh` — 统一入口（自有 venv）

## 权限（写死在桥里）
- 主人（config.json 的 owner_c2c_openid / owner_group_openids）：全权限
- 群友 @：role=guest、restricted=true，只能闲聊答疑；每人冷却 60 秒、每人每日 20 条、全体每日 100 条（config 可调），超限静默丢弃
- 陌生人私聊：忽略不入队，只把 openid 记入 data/unknown-senders.log
- 主人自动绑定默认关闭（auto_bind_first_c2c=false），防陌生人抢绑

## 部署步骤（主对话执行）
1. 建 venv：`python3 -m venv ~/workspace/qq-bridge/venv && venv/bin/pip install -r requirements.txt`
2. 凭证初始化：用户在安全入口运行 `run-qq.sh init-secret` 填 AppID/AppSecret（不回显，直接 AES 加密落盘）。不要把密钥发聊天。
3. 启动 daemon：`run-qq.sh daemon-start`，`run-qq.sh health` 确认 connected。
4. 首次绑定主人：用户用 QQ 私聊新机器人发一条消息 → 主对话读 data/unknown-senders.log 核对 openid → 填入 data/config.json 的 owner_c2c_openid；再让用户在群里 @ 机器人一次，同样核对 member_openid 填入 owner_group_openids（私聊与群聊是两个 ID 空间，都要填）。重启 daemon 生效（config 启动时加载）。
5. 启用 hook：复制 hook-scripts/qq-watch.sh → ~/hooks/scripts/qq-bridge-watch.sh、qq-maintenance.sh → ~/hooks/scripts/qq-bridge-maintenance.sh，按两份 .hook.json 草案创建 hook 并启用。
6. 实测顺序：主人私聊 → 主人群 @ → 群友 @（确认受限）→ 陌生人私聊（确认无反应）→ 大群正式使用。

## 已知限制
- 图片识图发法：私聊直接发图即可（不用引用、不用 @）；群聊必须图和 @ 同一条，或引用图片消息再 @ 机器人，先发图再单独 @ 看不到。桥会把图片下载到云端本地 data/images/（目录 0700、文件 0600，单图限 10MB、只收 jpg/png/gif/webp、单条最多 4 张，保留 7 天且最多 200 张自动清理），入队消息带 images 本地路径，worker 读图后文字回复。群友也能发图识图答疑，权限与冷却/每日上限和文字一样；陌生人私聊的图片不下载。若本地下载失败（如 QQ 图片 CDN 从云端出口不可达），入队消息改带 image_urls 签名链接，走主聊天接力：hook worker 没有实时浏览器、browser.open 文本抓取也拿不到图片，worker 不在 QQ 回复失败，而在 summary 里附【待主聊天接力看图】块（session_type、to、msg_id、role、restricted、用户原话、image_urls；签名链接只出现在内部 summary，不写日志、不外发）。主聊天收到接力块后立刻用实时浏览器 browser.browse 打开图片（只看图返回描述和图中文字，不点击/登录/下载/转发，链接不复述），再用 run-qq.sh send --session <c2c|group> --to <to> --msg-id <msg_id> --key <msg_id> 被动回复 QQ（原消息 60 分钟窗口内，尽快处理）；guest 图片同样接力，回复前按 guest 受限规矩只闲聊答疑、不透露主人私人信息。浏览器也打不开时，主聊天才在 QQ 如实回复图没打开、请重发。文件/语音未做。
- 被动回复窗口：单聊/群聊 60 分钟（群主为管理员时群聊每条可回 50 次，单聊 4 次、群聊默认 5 次）；冷启动约 1 分钟在窗口内。主动推送未做（官方限制多、用户可关）。
- 主人插话优先：主人消息入队时排到群友消息前面。
- 往 QQ 发图片：`run-qq.sh send-image --session c2c|group --to OPENID --msg-id ID --key 幂等键 --file 本地路径`（或 `--url 直链`），官方媒体接口，不用 OneBot；占一次被动回复次数。
- 视频理解发法：私聊直接发视频；群聊视频和 @ 同一条，或引用视频消息再 @ 机器人。桥下载到 data/videos/（0700/0600，单视频限 50MB、只收 mp4/webm/avi、单条最多 2 个，保留 7 天最多 50 个文件自动清理），用 ffmpeg 均匀抽最多 6 帧 jpg + 抽音轨 mp3（无音轨则无），入队消息带 videos（path/frames/audio/duration），worker 看帧听音后文字回复。帧是均匀抽样，不是逐秒看完。需要本机装 ffmpeg。主人可用；群友默认关（config `video_enabled` 总开关默认开、`guest_video_enabled` 默认关，控制台可调），群友额度单独计、控制台视频组可调：`guest_video_daily_limit` 每人每日默认 2 个、`guest_video_daily_total_limit` 全体每日默认 5 个（0=不限），额度不足文字回复「今天的视频额度用完了，明天再发吧」。下载失败（如 CDN 不可达）入队带 video_urls 签名链接，同图片走主聊天浏览器接力（【待主聊天接力看视频】块），签名链接不写日志、不外发。
- 往 QQ 发视频：`run-qq.sh send-video --session c2c|group --to OPENID --msg-id ID --key 幂等键 --file 本地路径`（或 `--url 直链`），官方媒体接口 file_type=2，不用 OneBot；占一次被动回复次数，单文件上限 50MB。
- 群友识图单独额度：config `guest_image_daily_limit`（每人每日张数，默认 5，0=不限）、`guest_image_daily_total_limit`（全体每日，默认 20，0=不限），控制台可自由调配；额度不足的图不识图，文字回复告知「今天的识图额度用完了，明天再发吧」，文字部分照常回答。主人识图不受限。
- 指定群与黑名单：config `group_allowlist` 非空时只响应名单内群的群友（主人不受限），`guest_blocklist` 里的群友一律忽略；控制台可填，一行一个。
- 长文本按 1500 字分段；分段每段占一次被动回复次数，超长回复注意次数上限。
- 去重持久化落盘（data/seen-msgs.json，保留 24 小时）：daemon/机器重启后网关重投的旧消息也不会重复入队，另有 send 幂等键防重复回复。
- 秒回指令：群里 @ 或私聊发 `/ping` 桥直接回 `Pong！`（主人群友都可，不入队不唤醒 Muse、不吃群友额度，群友 60 秒冷却）；主人发 `/status` 秒回连接/心跳/队列/今日识图。控制台可调：开关 `instant_no_at_enabled`（群里不 @ 也能用秒回指令，默认关）、`ping_reply` 自定义 /ping 回复文字（默认 Pong！，≤100 字）。
- 队列孤儿回收：worker 认领后崩溃，processing 超 10 分钟无人续租即合并回 pending（按 message_id 去重），pending 非空也回收。
- 全链路自检：`run-qq.sh selftest` 查连接/心跳/token/队列/去重存储；看门狗每 30 分钟自动跑一次，失败才告警（1 小时防重复）。
- 断线加固：网关握手/Hello/Identify·Resume/心跳发送/收帧全设超时（收帧超过 3 个心跳间隔无帧判定卡死），心跳发送失败主动断开重连，重连日志带次数与存活时长；进程活着但心跳过期 ≥180 秒时，`daemon-start` 验 cmdline 确认是本桥 daemon 后杀掉重拉（防 pid 复用误杀，刚拉起窗口不杀）。云端机器休眠/重启造成的断线治不了，靠 Resume 补投 + 恢复提醒兜底。
- AppSecret 与解密密钥同机存储：防单文件泄露/误发/进备份，不防整机攻破。泄露时在 QQ 开放平台重置 AppSecret 后重跑 init-secret。
- config.json 改动热加载生效（daemon 每条消息/心跳查 mtime，不用重启不断线）；控制台保存设置默认只是暂存，回主聊天喊 Muse 执行写入。
- 自动生效（控制台开关，默认关）：控制台「保存设置后自动生效」开关 `auto_apply_enabled`（默认关）+ 检查间隔 `auto_apply_interval_min`（1/3/5/10 分钟档位，默认 3）。检查任务默认停用：开关关着零消耗、不检查。用户在控制台打开开关后回主聊天告诉 Muse 启动检查任务，之后定时检查按间隔取暂存设置、经 `run-qq.sh apply-staged` 校验白名单字段后写 config 热加载（含密钥更换的加密搬运+重启桥），成功静默、失败才报告；改间隔后检查任务自动改到新间隔。代价：检查靠定时唤醒 Muse，启动后按间隔醒来（1 分钟≈每天 1440 次、3 分钟≈480 次、5 分钟≈288 次、10 分钟≈144 次唤醒），间隔越短越吃额度；保持关则零消耗，保存后回主聊天喊 Muse 执行。

## 图片识图故障排查（V1.2 实测结论，2026-12-24）
1. 发法：私聊直接发图（不用引用）；群聊图和 @ 同一条，或引用图片再 @；群里先发图再单独 @ 看不到。
2. 全量群消息档下 @ 只走 GROUP_MESSAGE_CREATE，靠 mentions is_you/bot 识别入队，非 @ 只记上下文。
3. 引用图片附件在 msg_elements 嵌套层，递归提取。
4. QQ 图片 CDN multimedia.nt.qq.com.cn 从云端 shell 出口不可达，官方无带 token 下载接口；browser.open 拿不到图片，hook worker 无 browser.browse。
5. 解决办法：下载失败入队 image_urls，worker 交主聊天接力，主聊天 browser.browse 看图后 run-qq.sh send 回复；首次审核卡选「始终允许」该域名后不再弹。签名链接不外发不写日志。本地下载恢复则自动本地读图。
6. 群友可发图，限额照旧；陌生人私聊图不下载。
