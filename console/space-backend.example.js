// QQ 桥控制台空间 — 后端参考实现（伪代码级）
//
// 这是给部署的 Muse 照抄的模板，不是可直接运行的文件：
// - `store` 是空间私有数据库的占位接口（get/set/del），按 Muse 空间
//   实际提供的存储 API 替换。
// - action 的注册方式、请求/响应形状按空间 API 调整；每个 handler
//   第一行必须是主人校验（isOwner），非主人直接拒绝。
// - AES-256-GCM 用 Node 内置 crypto，格式与桥 code/qqbot.py 兼容：
//   随机 32 字节密钥、12 字节 nonce、AAD "qq-bridge-v1"，
//   明文 JSON {"app_id","app_secret"}，
//   密文 JSON {"v":1,"nonce":base64,"ciphertext":base64}。

const crypto = require("crypto");

// const store = ...; // 空间私有存储：await store.get(key) / set(key, val) / del(key)

function requireOwner(ctx) {
  if (!ctx || !ctx.isOwner) throw new Error("owner only");
}

function encryptSecret(appId, appSecret) {
  const key = crypto.randomBytes(32);
  const nonce = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv("aes-256-gcm", key, nonce);
  cipher.setAAD(Buffer.from("qq-bridge-v1"));
  const payload = Buffer.from(
    JSON.stringify({ app_id: appId, app_secret: appSecret }), "utf8");
  const ct = Buffer.concat([cipher.update(payload), cipher.final(),
                            cipher.getAuthTag()]);
  const secretEnc = JSON.stringify({
    v: 1,
    nonce: nonce.toString("base64"),
    ciphertext: ct.toString("base64"),
  }) + "\n";
  return { secretEnc, keyBase64: key.toString("base64") };
}

const actions = {
  // 页面读取：状态/日志（Muse pushStatus 写入的）、暂存状态、当前设置
  async getStatus(ctx) {
    requireOwner(ctx);
    const status = (await store.get("status")) || null;
    const stagedSecret = await store.get("stagedSecret");
    const stagedSettings = await store.get("stagedSettings");
    const settings = (await store.get("settings")) || null;
    return {
      status, // {health, bound, pending, recentDrops, logTail, updatedAt}
      secretStaged: !!stagedSecret,
      secretStagedAt: stagedSecret ? stagedSecret.savedAt : null,
      settingsStaged: !!stagedSettings,
      settings,
    };
  },

  // 页面提交密钥：加密暂存，永不回显；覆盖未搬运暂存需二次确认
  async saveSecret(ctx, { appId, appSecret, confirmOverwrite }) {
    requireOwner(ctx);
    if (!appId || !appSecret) throw new Error("AppID/AppSecret 不能为空");
    const existing = await store.get("stagedSecret");
    if (existing && !confirmOverwrite) {
      return { ok: false, needConfirm: true, stagedAt: existing.savedAt };
    }
    const { secretEnc, keyBase64 } = encryptSecret(
      String(appId).trim(), String(appSecret).trim());
    // 明文到此为止，不写日志、不进返回字段
    await store.set("stagedSecret",
      { secretEnc, keyBase64, savedAt: new Date().toISOString() });
    return { ok: true };
  },

  // Muse 取暂存密钥搬运落盘（secret.enc + .key，0600）
  async getStagedSecret(ctx) {
    requireOwner(ctx);
    const s = await store.get("stagedSecret");
    if (!s) return { staged: false };
    return { staged: true, secretEnc: s.secretEnc,
             keyBase64: s.keyBase64, savedAt: s.savedAt };
  },

  async clearStagedSecret(ctx) {
    requireOwner(ctx);
    await store.del("stagedSecret");
    return { cleared: true };
  },

  // ID 名单清洗：数组或多行文本 → trim/去空/去重/上限 200/单项 128 字
  function cleanIdList(v) {
    const arr = Array.isArray(v) ? v : String(v ?? "").split(/\n/);
    return [...new Set(arr.map((x) => String(x).trim())
      .filter(Boolean).map((x) => x.slice(0, 128)))].slice(0, 200);
  }

  // 页面保存权限设置：暂存待 Muse 取走写 config 并重启桥
  async saveSettings(ctx, { groupEnabled, recoveryNoticeEnabled,
                            imageEnabled, guestImageEnabled,
                            videoEnabled, guestVideoEnabled,
                            guestCooldownSecs, guestDailyLimit,
                            guestDailyTotalLimit,
                            instantNoAtEnabled, pingReply,
                            groupAllowlist, guestBlocklist,
                            guestImageDailyLimit,
                            guestImageDailyTotalLimit,
                            guestVideoDailyLimit,
                            guestVideoDailyTotalLimit,
                            autoApplyEnabled, autoApplyIntervalMin }) {
    requireOwner(ctx);
    const num = (v, lo, hi, name) => {
      const n = Number(v);
      if (!Number.isInteger(n) || n < lo || n > hi) {
        throw new Error(`${name} 超出范围 ${lo}-${hi}`);
      }
      return n;
    };
    const settings = {
      group_enabled: !!groupEnabled,
      recovery_notice_enabled: recoveryNoticeEnabled !== false,
      image_enabled: imageEnabled !== false,
      guest_image_enabled: guestImageEnabled !== false,
      video_enabled: videoEnabled !== false,
      guest_video_enabled: !!guestVideoEnabled,
      guest_cooldown_secs: num(guestCooldownSecs, 0, 3600, "冷却秒数"),
      guest_daily_limit: num(guestDailyLimit, 1, 10000, "每人每日上限"),
      guest_daily_total_limit:
        num(guestDailyTotalLimit, 1, 10000, "全体每日上限"),
      instant_no_at_enabled: !!instantNoAtEnabled,
      ping_reply: (String(pingReply ?? "").trim() || "Pong！").slice(0, 100),
      group_allowlist: cleanIdList(groupAllowlist),
      guest_blocklist: cleanIdList(guestBlocklist),
      guest_image_daily_limit:
        num(guestImageDailyLimit ?? 5, 0, 1000, "每人识图上限"),
      guest_image_daily_total_limit:
        num(guestImageDailyTotalLimit ?? 20, 0, 10000, "全体识图上限"),
      guest_video_daily_limit:
        num(guestVideoDailyLimit ?? 2, 0, 1000, "每人视频上限"),
      guest_video_daily_total_limit:
        num(guestVideoDailyTotalLimit ?? 5, 0, 10000, "全体视频上限"),
      auto_apply_enabled: !!autoApplyEnabled,
      auto_apply_interval_min:
        num(autoApplyIntervalMin ?? 3, 1, 60, "自动生效检查间隔"),
    };
    await store.set("stagedSettings",
      { settings, savedAt: new Date().toISOString() });
    await store.set("settings", settings);
    return { ok: true };
  },

  async getStagedSettings(ctx) {
    requireOwner(ctx);
    const s = await store.get("stagedSettings");
    if (!s) return { staged: false };
    return { staged: true, settings: s.settings, savedAt: s.savedAt };
  },

  async clearStagedSettings(ctx) {
    requireOwner(ctx);
    await store.del("stagedSettings");
    return { cleared: true };
  },

  // Muse 把桥状态与最近日志搬运进来供页面展示（手动刷新，不轮询）
  // payload 不得含密钥、token、消息正文、openid 全量
  async pushStatus(ctx, { health, bound, pending, recentDrops, logTail,
                          settings, imageTodayCount, imageLastResult }) {
    requireOwner(ctx);
    if (settings) await store.set("settings", settings);
    await store.set("status", {
      health, bound, pending, recentDrops,
      imageTodayCount: Number(imageTodayCount) || 0,
      imageLastResult: imageLastResult || "",
      logTail: Array.isArray(logTail) ? logTail.slice(-50) : [],
      updatedAt: new Date().toISOString(),
    });
    return { ok: true };
  },
};

module.exports = { actions };
