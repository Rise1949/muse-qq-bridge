# Muse QQ 桥 V1.6（文字 + 图片识图 + 视频理解 + 收发语音 + 收发文件）

新建独立 QQ 官方机器人 ⇄ 本桥（Muse 云端常驻）⇄ pending 队列 ⇄ hook 唤醒 Muse。
私聊 + 群聊 @ 都支持。架构与队列格式照微信桥。

## 功能
- 文字聊天：私聊 + 群聊 @，主人全权限，群友受限闲聊答疑（冷却/每日上限可调）
- 图片识图：私聊直接发图、群聊图+@ 或引用图+@；下载失败走主聊天浏览器接力；往 QQ 发图走官方媒体接口
- 视频理解与发送：私聊直接发视频、群聊视频+@ 或引用视频+@，抽帧+抽音轨理解后回复；`send-video` 往 QQ 发视频。群友发视频默认关，开启后每日上限可调（每人默认 2、全体默认 5，0=不限）
- 收语音：私聊直接发语音条、群聊语音+@ 或引用语音+@，优先 QQ 自带转写当正文，转写为空下载音频 worker 自己听
- 发语音：`send-voice` 往 QQ 发语音条（官方媒体接口 file_type=3，mp3 直传不用转 silk）；被动回复带 --msg-id，主动发送加 --proactive（群需群主打开「机器人主动在群聊内发言」）。主人要求语音回复时 worker 用 Muse 当前音色合成 mp3 再发；群友语音回复默认关（`guest_voice_enabled`）；「是否使用语音回复」`auto_voice_reply_enabled` 默认关，开着时主人回复按 `voice_reply_probability`（默认 30%，控制台 0–100 可调）概率改成语音条
- 收发文件：主人发的文件附件自动下载到 data/files/（单文件限 30MB、单条最多 2 个、保留 7 天最多 100 个），入队带 files 路径交给 worker 处理；群友默认不收（`guest_file_enabled` 默认关，防刷/防恶意文件）。往 QQ 发文件用 `send-file`（官方媒体接口 file_type=4，可选 --name 指定显示名；被动回复带 --msg-id，主动发送加 --proactive）。总开关 `file_enabled` 默认开。文件只落盘，不自动执行/解压
- 忽略 @全体成员：默认开（控制台开关），单独 @全体 不唤醒，同时 @全体+@机器人仍回复；只有 @ 到机器人本人才唤醒
- 控制台（可选 Space）：状态/日志/权限开关/限额；保存后脚本盯暂存自动唤醒 Muse 应用生效，无开关、不用回主聊天喊
- 秒回指令 `/ping`（回复文字可自定义）、主人 `/status`，不唤醒 Muse 不吃额度
- 表情翻译：QQ 小黄脸标记入队/存上下文前翻成 `[表情: 名称]`（ext 自带名字优先，常用 faceId 查表兜底），自定义表情包翻成 `[表情包]`（图本身仍走识图通道）；Unicode emoji 原样保留
- 断线加固：网关全链路超时、心跳过期杀进程重拉、重连日志、去重持久化、队列孤儿回收、30 分钟全链路自检
- 密钥 AES-256-GCM 加密落盘，经私人控制台加密暂存录入，永不进聊天

## 更新注意事项（V1.6）
V1.6 含：收发文件（send-file 官方接口 file_type=4、单文件限 30MB、被动+主动；收文件下载 data/files/ 保留 7 天最多 100 个、群友默认不收 guest_file_enabled 默认关、总开关 file_enabled 默认开；文件只落盘不执行不解压）。
V1.5 含：发语音（send-voice 被动+主动、语音回复开关默认关+触发概率、控制台语音组）、收语音（QQ 自带转写当正文、转写为空下载音频兜底）。
V1.4 含：视频接收理解+发送、忽略 @全体成员、群友视频每日上限可调、断线加固。（V1.4 的自动生效开关+检查间隔已在 V1.5 改为脚本盯暂存、无开关。）

升级步骤：
1. 拉最新代码，覆盖 `code/`、`hook-scripts/`、`run-qq.sh`、`console/`；**不要覆盖也不要上传 `data/` 和 `venv/`**（密钥、配置、状态都在 data 里）。
2. 依赖有变时重装：`venv/bin/pip install -r requirements.txt`；视频理解需要本机装 ffmpeg。
3. hook 脚本同步到 ~/hooks/scripts/（watch/maintenance 各一份，含 -2 副本的同步两份）。
4. 重启桥：`run-qq.sh daemon-start`，`run-qq.sh health` 确认 connected；新配置键缺省值自动补齐，旧 config 不用改。
5. 有控制台的重新构建/更新 Space 后刷新，确认新开关在位。

注意：
- 自动生效无开关：hook 脚本每 10 秒盯暂存，无保存零唤醒零消耗，有保存才唤醒 Muse 应用；旧定时检查已废弃。
- 群友发图、发视频建议保持默认关（费额度）；要开在控制台开，并设好每日上限（0=不限，慎用）。
- 额度：群友文字冷却 60 秒、每人每日 20 条、全体每日 100 条；识图每人每日 5 张、全体 20 张；视频每人每日 2 个、全体 5 个。均可在控制台调，超限静默丢弃或文字告知。
- 密钥（AppSecret）永不进聊天、永不回显，只走私人控制台加密暂存或本机 init-secret；泄露立刻在 QQ 开放平台重置。
- `data/`、`venv/` 绝不上传 GitHub、不进备份分享；仓库只放代码与说明书。
- 云端机器休眠/重启会断线，靠看门狗重拉 + Resume 补投恢复；真 24 小时在线需搬到常开机器。

## 目录
- `code/qqbot.py` — 桥程序（daemon / send / init-secret / health）
- `data/`（0700）— secret.enc（AES-256-GCM 密文）、.key（解密密钥，与密文分开存）、config.json、状态与日志；文件均 0600
- `hook-scripts/` — qq-watch.sh（5 秒查队列）、qq-maintenance.sh（2 分钟看门狗）、qq-console-apply.hook.json（10 秒盯控制台暂存，有保存才唤醒应用）、三份 hook 定义草案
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
5. 启用 hook：复制 hook-scripts/qq-watch.sh → ~/hooks/scripts/qq-bridge-watch.sh、qq-maintenance.sh → ~/hooks/scripts/qq-bridge-maintenance.sh，按三份 .hook.json 草案创建 hook 并启用（qq-console-apply 脚本内嵌在草案 script 字段，控制台 Space slug 与 app.db 路径按实际部署改）。
6. 实测顺序：主人私聊 → 主人群 @ → 群友 @（确认受限）→ 陌生人私聊（确认无反应）→ 大群正式使用。

## 已知限制
- 图片识图发法：私聊直接发图即可（不用引用、不用 @）；群聊必须图和 @ 同一条，或引用图片消息再 @ 机器人，先发图再单独 @ 看不到。桥会把图片下载到云端本地 data/images/（目录 0700、文件 0600，单图限 10MB、只收 jpg/png/gif/webp、单条最多 4 张，保留 7 天且最多 200 张自动清理），入队消息带 images 本地路径，worker 读图后文字回复。群友也能发图识图答疑，权限与冷却/每日上限和文字一样；陌生人私聊的图片不下载。若本地下载失败（如 QQ 图片 CDN 从云端出口不可达），入队消息改带 image_urls 签名链接，走主聊天接力：hook worker 没有实时浏览器、browser.open 文本抓取也拿不到图片，worker 不在 QQ 回复失败，而在 summary 里附【待主聊天接力看图】块（session_type、to、msg_id、role、restricted、用户原话、image_urls；签名链接只出现在内部 summary，不写日志、不外发）。主聊天收到接力块后立刻用实时浏览器 browser.browse 打开图片（只看图返回描述和图中文字，不点击/登录/下载/转发，链接不复述），再用 run-qq.sh send --session <c2c|group> --to <to> --msg-id <msg_id> --key <msg_id> 被动回复 QQ（原消息 60 分钟窗口内，尽快处理）；guest 图片同样接力，回复前按 guest 受限规矩只闲聊答疑、不透露主人私人信息。浏览器也打不开时，主聊天才在 QQ 如实回复图没打开、请重发。收文件已做（见下）。收语音已做：语音附件优先用 QQ 自带转写 asr_refer_text 当正文（[语音转文字]），转写为空才下载 WAV 到 data/voices/ 让 worker 自己听；voice_receive_enabled 默认开。
- 被动回复窗口：单聊/群聊 60 分钟（群主为管理员时群聊每条可回 50 次，单聊 4 次、群聊默认 5 次）；冷启动约 1 分钟在窗口内。主动推送未做（官方限制多、用户可关）。
- 主人插话优先：主人消息入队时排到群友消息前面。
- 往 QQ 发图片：`run-qq.sh send-image --session c2c|group --to OPENID --msg-id ID --key 幂等键 --file 本地路径`（或 `--url 直链`），官方媒体接口，不用 OneBot；占一次被动回复次数。
- 视频理解发法：私聊直接发视频；群聊视频和 @ 同一条，或引用视频消息再 @ 机器人。桥下载到 data/videos/（0700/0600，单视频限 50MB、只收 mp4/webm/avi、单条最多 2 个，保留 7 天最多 50 个文件自动清理），用 ffmpeg 均匀抽最多 6 帧 jpg + 抽音轨 mp3（无音轨则无），入队消息带 videos（path/frames/audio/duration），worker 看帧听音后文字回复。帧是均匀抽样，不是逐秒看完。需要本机装 ffmpeg。主人可用；群友默认关（config `video_enabled` 总开关默认开、`guest_video_enabled` 默认关，控制台可调），群友额度单独计、控制台视频组可调：`guest_video_daily_limit` 每人每日默认 2 个、`guest_video_daily_total_limit` 全体每日默认 5 个（0=不限），额度不足文字回复「今天的视频额度用完了，明天再发吧」。下载失败（如 CDN 不可达）入队带 video_urls 签名链接，同图片走主聊天浏览器接力（【待主聊天接力看视频】块），签名链接不写日志、不外发。
- 往 QQ 发视频：`run-qq.sh send-video --session c2c|group --to OPENID --msg-id ID --key 幂等键 --file 本地路径`（或 `--url 直链`），官方媒体接口 file_type=2，不用 OneBot；占一次被动回复次数。为什么压缩：QQ 官方媒体接口单文件上限实测约 10MB，超限报 40093011 直接发不出去（接收下载上限仍是 50MB，不受影响）。所以本地文件超 10MB 会先自动用 ffmpeg 压缩（720 宽，仍超再 480 宽）再发送，压缩失败明确报错；压缩后发出的视频，桥会紧接着在 QQ 补一条文字说明原因（「原视频 XXMB 超过 QQ 官方接口约 10MB 上限，已自动压缩后发送」，私聊群聊都发，未压缩不发；说明发送失败不影响视频已发，只记日志）。`--url` 直链无法本地压缩，须直链本身在约 10MB 内。
- 往 QQ 发语音：`run-qq.sh send-voice --session c2c|group --to OPENID --msg-id ID --key 幂等键 --file 本地mp3`（或 `--url 直链`），官方媒体接口 file_type=3，mp3/wav/ogg/silk/amr，单文件 ≤10MB；占一次被动回复次数。主动发送加 `--proactive` 且不带 --msg-id（群需群主打开「机器人主动在群聊内发言」开关，私聊受主动配额限制）。主人让 Muse 语音回复时，worker 用 `/opt/hatch/bin/tts speak --language zh` 以 Muse 当前说话音色（default）合成 mp3 再 send-voice；在这里换音色，QQ 语音跟着换。群友要求语音回复默认拒绝（`guest_voice_enabled` 默认关，控制台可开）。「是否使用语音回复」`auto_voice_reply_enabled` 默认关：关时只有主人明确要求才发语音；开时每条主人回复（≤200 字）按 `voice_reply_probability` 概率（默认 30%，控制台可调 0–100）改成语音条，超长仍文字。`voice_reply_enabled` 为配置项总开关（默认开，不上控制台），关时 send-voice 直接拒绝。
- 往 QQ 发文件：`run-qq.sh send-file --session c2c|group --to OPENID --msg-id ID --key 幂等键 --file 本地路径 [--name 显示名]`（或 `--url 直链`），官方媒体接口 file_type=4，单文件限 30MB；占一次被动回复次数。主动发送加 `--proactive` 且不带 --msg-id（群需群主打开「机器人主动在群聊内发言」）。收文件：主人私聊直接发文件、群聊文件+@ 或引用文件+@，桥下载到 data/files/（0700/0600）入队带 files（path/filename/size）；下载失败入队带 file_urls 签名链接走主聊天接力，不在 QQ 贴链接。群友文件默认不下载（`guest_file_enabled` 默认关），只文字提示未开启。收到文件只落盘，不自动执行、不自动解压，worker 按主人指令处理。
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
- 自动生效（脚本盯暂存，默认开）：本地 hook 脚本 `qq-console-apply` 每 10 秒只读检查控制台暂存表（staged_settings/staged_secret），无暂存零唤醒零额度；发现保存才唤醒 Muse 一次应用设置/搬运密钥并同步控制台。休眠只延迟不丢失：暂存不应用不消失，机器醒来首次巡查补应用；按保存时间去重，失败不清暂存、5 分钟后重试唤醒（最多 5 次）。旧的定时检查（auto_apply 开关+间隔档位）已废弃，配置字段保留兼容。
- 自动生效可能出现的问题：云端休眠时保存只会延迟、醒来补应用（不丢失）；唤醒后 worker 冷启动约一分钟，保存到真正生效不是秒级；应用失败不清暂存、5 分钟重试最多 5 次，仍失败会在主聊天报告，之后需手动处理（暂存还在控制台显示待生效）；脚本里的控制台 slug/app.db 路径与实际部署不一致时会一直静默不唤醒，部署后务必保存一次实测；数据库被占用或读不到时本轮静默、下一轮 10 秒后自动再查；连续快速保存只应用最新一份（暂存表只留最新）；密钥暂存应用会重启桥，期间短暂断线、靠 Resume 补投恢复。

## 图片识图故障排查（V1.2 实测结论，2026-12-24）
1. 发法：私聊直接发图（不用引用）；群聊图和 @ 同一条，或引用图片再 @；群里先发图再单独 @ 看不到。
2. 全量群消息档下 @ 只走 GROUP_MESSAGE_CREATE，靠 mentions is_you/bot 识别入队，非 @ 只记上下文。
3. 引用图片附件在 msg_elements 嵌套层，递归提取。
4. QQ 图片 CDN multimedia.nt.qq.com.cn 从云端 shell 出口不可达，官方无带 token 下载接口；browser.open 拿不到图片，hook worker 无 browser.browse。
5. 解决办法：下载失败入队 image_urls，worker 交主聊天接力，主聊天 browser.browse 看图后 run-qq.sh send 回复；首次审核卡选「始终允许」该域名后不再弹。签名链接不外发不写日志。本地下载恢复则自动本地读图。
6. 群友可发图，限额照旧；陌生人私聊图不下载。
