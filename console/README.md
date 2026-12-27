# QQ 桥控制台空间 — 规格说明

控制台空间是可选的：部署时 Muse 先问用户是否创建（说明用途：录密钥、看状态、改开关；代价：多一个空间，设置改动需 Muse 执行重启才生效）。用户选要才按本规格创建「QQ桥控制台」空间；选不要则跳过空间，密钥走 Muse 安全录入流程，设置在主聊天改，状态问 Muse 查。参考实现见 `space-backend.example.js`（伪代码级，需按 Muse 空间 API 调整存储与 action 注册方式）。

## 为什么需要暂存搬运

空间后端被沙箱隔离，只能访问空间自己的目录和私有数据库，**读不到**桥的 `~/workspace/qq-bridge/` 目录。所以所有数据交换走暂存：

- **密钥 / 设置改动**：空间内加密或暂存 → Muse 在主聊天取走 → 搬运落盘/写 config 并重启桥 → 清除暂存。
- **状态 / 日志**：Muse 查完桥后经 `pushStatus` 写入空间，页面只展示。手动刷新，不轮询（省额度）。

## 四个区

1. **状态**：桥连接状态（connected/error）、主人私聊/群聊绑定情况、pending 队列积压数、最近掉线次数与时间、今日识图次数、最近一次识图结果、数据更新时间。手动点刷新时由 Muse 搬运新数据进来。
2. **密钥录入/更换**：AppID + AppSecret 表单。提交后后端用 AES-256-GCM 加密（与桥 `code/qqbot.py` 的 `init-secret` 格式兼容：随机 32 字节密钥、12 字节 nonce、AAD 为 `qq-bridge-v1`，明文为 JSON `{"app_id","app_secret"}`，密文文件为 JSON `{"v":1,"nonce":base64,"ciphertext":base64}`），暂存 `secretEnc` 原文与解密密钥的 base64、保存时间。**只存密文，不存明文，永不回显**；已有未搬运暂存时覆盖需二次确认。页面只显示“已暂存/已搬运”状态。
3. **权限设置**：群聊开关（开=私聊+群聊；关=仅私聊，群 @ 一律忽略）、恢复提醒开关、图片识图组（允许识图开关默认开，关=图片不下载不接力只文字提示；群友可发图开关默认开，关=仅主人识图）、视频组（允许视频开关 videoEnabled→video_enabled 默认开；群友可发视频开关 guestVideoEnabled→guest_video_enabled 默认关；群友视频额度两个数字输入：每人每日 guestVideoDailyLimit→guest_video_daily_limit 默认 2 个、全体每日 guestVideoDailyTotalLimit→guest_video_daily_total_limit 默认 5 个，0=不限，额度用完回复「今天的视频额度用完了，明天再发吧」）、群友冷却秒数、群友每人每日上限、全体每日上限。saveSettings 暂存字段含 imageEnabled/guestImageEnabled，对应桥 config 的 image_enabled/guest_image_enabled；另有秒回指令组：开关「群里不艾特也能用秒回指令」（instantNoAtEnabled→instant_no_at_enabled，默认关）与「/ping 回复文字」输入框（pingReply→ping_reply，默认 Pong！、≤100 字、留空恢复默认），群友触发 /ping 有 60 秒冷却（桥侧实现）；另有指定群与黑名单组：「指定群名单 group_openid」「群友黑名单 member_openid」两个多行输入框（一行一个 ID），字段 groupAllowlist→group_allowlist（留空=所有群响应，填了只响应名单内群的群友，主人不受限）、guestBlocklist→guest_blocklist（名单内群友 @ 一律忽略），贯通全部设置动作；图片识图组另有群友识图单独额度两个数字输入：每人每日识图上限（guestImageDailyLimit→guest_image_daily_limit，默认 5 张、0=不限）与全体每日识图上限（guestImageDailyTotalLimit→guest_image_daily_total_limit，默认 20 张、0=不限），额度用完文字回复「今天的识图额度用完了，明天再发吧」。保存只是暂存、不会自动生效：用户必须回主聊天告诉 Muse 一声，Muse 取走写入桥 `data/config.json` 后桥热加载生效（不用重启）。页面注明“保存后回主聊天告诉 Muse 一声”。「自动生效」组：开关「保存设置后自动生效」autoApplyEnabled→auto_apply_enabled（默认关）+ 检查间隔 autoApplyIntervalMin→auto_apply_interval_min（1/3/5/10 分钟档位，默认 3）贯通全部设置动作；检查任务默认停用，开关关着零消耗、不检查；页面文案注明「打开后回主聊天告诉 Muse 启动检查」；用户打开并告知后 Muse 启动按间隔的定时检查自动搬运生效（改间隔后检查任务自动同步）；代价是启动后按间隔唤醒 Muse 吃额度（1 分钟≈每天 1440 次、3 分钟≈480 次、5 分钟≈288 次、10 分钟≈144 次）。
4. **最近日志**：桥日志最近几十行（Muse 搬运），不含密钥、token、消息正文。

## Actions（全部主人限定 isOwner，非主人一律拒绝）

| Action | 谁调用 | 作用 |
|---|---|---|
| `getStatus` | 页面 | 返回最近一次 pushStatus 的状态+日志、密钥暂存状态、当前设置 |
| `saveSecret` | 页面提交 | 加密暂存 AppID/AppSecret（覆盖未搬运暂存需 `confirmOverwrite`） |
| `getStagedSecret` | Muse | 取暂存的 secretEnc / keyBase64 / savedAt |
| `clearStagedSecret` | Muse | 搬运完成后清除暂存 |
| `saveSettings` | 页面提交 | 暂存权限设置改动（群聊/恢复提醒/识图开关、冷却、上限；识图字段 imageEnabled/guestImageEnabled） |
| `getStagedSettings` | Muse | 取暂存设置 |
| `clearStagedSettings` | Muse | 执行完成后清除暂存 |
| `pushStatus` | Muse | 写入桥状态与最近日志供页面展示（含 settings.imageEnabled/guestImageEnabled、status.imageTodayCount/imageLastResult） |

## 安全要求

- 所有 action 严格主人限定（isOwner 校验在后端，不靠前端隐藏）。
- 密钥明文只在 `saveSecret` 的请求处理瞬间存在，加密后立即丢弃；不写日志、不回显、不进任何返回字段。
- 暂存被取走后必须清除；页面能看到暂存是否已被搬运。
- 设置数值做范围校验（冷却 0–3600 秒、每日上限 1–10000），非法值拒绝保存。
