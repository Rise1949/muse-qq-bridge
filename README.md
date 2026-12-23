# QQ 官方机器人桥 v1（文字版）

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
- 只文字；图片/文件/语音未做（v2 再加）。
- 被动回复窗口：单聊/群聊 60 分钟（群主为管理员时群聊每条可回 50 次，单聊 4 次、群聊默认 5 次）；冷启动约 1 分钟在窗口内。主动推送未做（官方限制多、用户可关）。
- 长文本按 1500 字分段；分段每段占一次被动回复次数，超长回复注意次数上限。
- 去重为内存 1 小时窗口；daemon 重启后网关重投的旧消息可能重复入队，靠 send 幂等键防重复回复。
- AppSecret 与解密密钥同机存储：防单文件泄露/误发/进备份，不防整机攻破。泄露时在 QQ 开放平台重置 AppSecret 后重跑 init-secret。
- config.json 改动需重启 daemon 生效。
