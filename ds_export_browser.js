/* ============================================================================
 * DeepSeek 网页端聊天历史导出脚本（浏览器控制台 / Tampermonkey）
 *
 * ⚠️ 免责声明（务必先读）
 *   - 非官方工具：与 DeepSeek、Nowledge Labs 均无关联，未获任何授权。
 *   - 本脚本调用 chat.deepseek.com 网页端自身使用的接口，**不是**公开 API；
 *     这类接口随时可能变更、限流或封禁，使用风险自负。
 *   - 只应导出【你自己账号下、你自己产生的】对话数据，不要用它抓别人的内容。
 *   - 请优先使用 DeepSeek 官方「设置 → 导出所有数据」；下面 ds2m.official()
 *     就是替你触发这个官方导出任务，属于风险最低的路径。
 *   - ds2m.crawl() 直接翻接口批量抓取，请自觉限速（默认 delayMs 已放慢），
 *     因违反服务条款导致的账号风险由使用者自行承担。
 *
 * 用法：
 *   1) 在浏览器里登录 https://chat.deepseek.com （网页版，不是客户端）
 *   2) F12 打开控制台 → Console → 粘贴本文件全部内容 → 回车
 *   3) 任选一种导出方式：
 *        ds2m.official()          推荐：调用 DeepSeek 官方「导出所有数据」任务，拿到下载链接
 *        ds2m.crawl()             备用：直接翻 API 把所有会话+消息抓成 JSON 文件
 *        ds2m.crawl({maxChats: 20})   先小样本试跑
 *        ds2m.probe()             只探测结构与鉴权是否可用，不导出数据
 *   4) 把下载得到的文件放到 deepseek2mem 目录，再用 deepseek_to_mem.py 导入 Mem
 *
 * 说明：脚本只在你已登录的 DeepSeek 标签页里读取你自己的数据，不上传到任何第三方。
 * ========================================================================== */
(function () {
  const API_BASE = "https://chat.deepseek.com/api/v0";
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // ---------- 鉴权 ----------
  // 页面自己的请求会带 Authorization: Bearer <token>；这里同时尝试
  // localStorage / cookie 里的 token，并在失败时用 fetch 钩子被动捕获。
  let capturedAuth = null;
  (function hookFetch() {
    if (window.__ds2mHooked) return;
    window.__ds2mHooked = true;
    const orig = window.fetch.bind(window);
    window.fetch = function (input, init) {
      try {
        const url = typeof input === "string" ? input : (input && input.url) || "";
        const h = (init && init.headers) || (typeof input === "object" && input.headers) || null;
        if (url.includes("/api/v0/") && h) {
          const get = (k) => (typeof h.get === "function" ? h.get(k) : h[k]);
          const auth = get("Authorization") || get("authorization");
          if (auth && /^Bearer /.test(auth)) capturedAuth = auth.replace(/^Bearer\s+/i, "");
        }
      } catch (_) { /* 忽略 */ }
      return orig(input, init);
    };
  })();

  function guessToken() {
    if (capturedAuth) return { token: capturedAuth, from: "fetch-hook" };
    // 1) cookie: token=...
    const m = document.cookie.match(/(?:^|;\s*)token=([^;]+)/);
    if (m) return { token: decodeURIComponent(m[1]), from: "cookie:token" };
    // 2) localStorage 里名字含 token 的短字符串
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i) || "";
      if (!/token/i.test(k)) continue;
      const v = localStorage.getItem(k) || "";
      if (v.length > 16 && v.length < 2000 && !/^[[{]/.test(v)) {
        return { token: v.replace(/^"|"$/g, ""), from: "localStorage:" + k };
      }
    }
    return null;
  }

  async function apiGet(path, query) {
    const qs = query ? "?" + new URLSearchParams(query).toString() : "";
    const auth = guessToken();
    const headers = { Accept: "application/json" };
    if (auth) headers.Authorization = "Bearer " + auth.token;
    const res = await fetch(API_BASE + path + qs, {
      headers,
      credentials: "include",
    });
    const text = await res.text();
    let json;
    try { json = JSON.parse(text); } catch (_) {
      throw new Error(path + " 返回非 JSON (HTTP " + res.status + ")：" + text.slice(0, 200));
    }
    if (json.code !== 0) {
      throw new Error(path + " 业务错误 code=" + json.code + " biz_code=" +
        (json.data && json.data.biz_code) + " msg=" + (json.msg || json.message || ""));
    }
    return (json.data && json.data.biz_data) || {};
  }

  // ---------- 官方导出任务 ----------
  async function official() {
    console.info("[ds2m] 触发 DeepSeek 官方「导出所有数据」…");
    try {
      await apiGet("/export_all", {});
    } catch (e) {
      console.warn("[ds2m] export_all 调用提示：", e.message, "（若已在网页设置里点过导出，可忽略）");
    }
    for (let i = 0; i < 40; i++) {
      let d;
      try { d = await apiGet("/download_export_history", {}); }
      catch (e) { console.warn("[ds2m] 查询导出状态失败：", e.message); }
      const status = d && (d.status || (d.biz_data && d.biz_data.status));
      const url = d && (d.history_download_url || d.legacy_history_download_url);
      console.info(`[ds2m] 第 ${i + 1} 次查询 → status=${status || "EMPTY"}`);
      if (url) {
        const urls = [d.history_download_url, d.legacy_history_download_url].filter(Boolean);
        console.info("[ds2m] 下载地址：", urls);
        for (const u of urls) {
          const name = "deepseek_official_" + (u.includes("legacy") ? "legacy" : "main") + ".json";
          try {
            const r = await fetch(u);
            if (!r.ok) throw new Error("HTTP " + r.status);
            const blob = await r.blob();
            downloadBlob(blob, name);
            console.info("[ds2m] 已下载 →", name);
          } catch (e) {
            console.warn(`[ds2m] 自动下载失败（${e.message}）。请手动点击下载链接：\n${u}`);
            const a = document.createElement("a");
            a.href = u; a.target = "_blank"; a.rel = "noopener";
            document.body.appendChild(a); a.click(); a.remove();
          }
        }
        return { ok: true, urls };
      }
      if (status === "EMPTY") {
        console.warn("[ds2m] 后端说没有导出任务。请到 DeepSeek 设置里点一次「导出所有数据」，或改用 ds2m.crawl()。");
        return { ok: false, reason: "no task" };
      }
      await sleep(5000);
    }
    console.warn("[ds2m] 等待超时。DeepSeek 生成导出包需要时间，几分钟后重跑 ds2m.official() 即可拿到链接。");
    return { ok: false, reason: "timeout" };
  }

  // ---------- API 爬取 ----------
  async function listSessions(opts) {
    const pageSize = opts.pageSize || 50;
    const sessions = new Map();
    // 从"现在"往旧翻（lte）
    let cursor = Math.floor(Date.now() / 1000) + 3600;
    for (let page = 0; page < (opts.maxPages || 400); page++) {
      let d;
      try {
        d = await apiGet("/chat_session/fetch_page", {
          count: String(pageSize),
          "lte_cursor.updated_at": String(cursor),
          "lte_cursor.pinned": "false",
        });
      } catch (e) {
        console.warn("[ds2m] lte 翻页失败，改用 gte 模式：", e.message);
        break;
      }
      const list = d.chat_sessions || [];
      if (!list.length) break;
      let oldest = cursor;
      for (const s of list) {
        sessions.set(String(s.id), s);
        const ua = Number(s.updated_at || 0);
        if (ua && ua < oldest) oldest = ua;
      }
      console.info(`[ds2m] 会话列表第 ${page + 1} 页：本页 ${list.length}，累计 ${sessions.size}`);
      if (!d.has_more) break;
      if (oldest >= cursor) break;
      cursor = oldest;
      if (opts.maxChats && sessions.size >= opts.maxChats) break;
      await sleep(250);
    }
    // gte 兜底（有些账号只用 gte 游标）
    if (sessions.size === 0) {
      let cursorTs = 0;
      for (let page = 0; page < (opts.maxPages || 400); page++) {
        const d = await apiGet("/chat_session/fetch_page", {
          count: String(pageSize),
          "gte_cursor.updated_at": String(cursorTs),
          "gte_cursor.pinned": "false",
        });
        const list = d.chat_sessions || [];
        if (!list.length) break;
        let newest = cursorTs;
        for (const s of list) {
          sessions.set(String(s.id), s);
          const ua = Number(s.updated_at || 0);
          if (ua > newest) newest = ua;
        }
        console.info(`[ds2m] (gte) 第 ${page + 1} 页：累计 ${sessions.size}`);
        if (!d.has_more || newest <= cursorTs) break;
        cursorTs = newest;
        if (opts.maxChats && sessions.size >= opts.maxChats) break;
        await sleep(250);
      }
    }
    return [...sessions.values()];
  }

  async function fetchMessages(chatSessionId) {
    const d = await apiGet("/chat/history_messages", { chat_session_id: chatSessionId });
    return {
      session: d.chat_session || null,
      messages: d.chat_messages || [],
      cache_control: d.cache_control || null,
    };
  }

  async function crawl(opts) {
    opts = opts || {};
    const auth = guessToken();
    console.info("[ds2m] 鉴权来源：", auth ? auth.from : "仅依赖 cookie（若报 401 请用 ds2m.probe() 排查）");
    const sessions = await listSessions(opts);
    console.info(`[ds2m] 共发现 ${sessions.length} 个会话，开始逐个抓取消息…`);
    const out = [];
    let msgs = 0;
    for (let i = 0; i < sessions.length; i++) {
      const s = sessions[i];
      let r;
      try {
        r = await fetchMessages(String(s.id));
      } catch (e) {
        console.warn(`[ds2m] 会话 ${s.id} 抓取失败：`, e.message);
        out.push({ chat_session_id: String(s.id), title: s.title, updated_at: s.updated_at, created_at: s.created_at, model_type: s.model_type, error: e.message, messages: [] });
        continue;
      }
      const sess = r.session || s;
      out.push({
        chat_session_id: String(s.id),
        title: sess.title || s.title || "",
        updated_at: sess.updated_at != null ? sess.updated_at : s.updated_at,
        created_at: sess.created_at != null ? sess.created_at : s.created_at,
        model_type: sess.model_type || s.model_type || null,
        pinned: !!(sess.pinned || s.pinned),
        message_count: (r.messages || []).length,
        messages: r.messages || [],
      });
      msgs += (r.messages || []).length;
      if ((i + 1) % 10 === 0 || i + 1 === sessions.length) {
        console.info(`[ds2m] 进度 ${i + 1}/${sessions.length}，累计消息 ${msgs}`);
      }
      await sleep(opts.delayMs != null ? opts.delayMs : 350);
    }
    const bundle = {
      exporter: "ds2m.crawl",
      exported_at: new Date().toISOString(),
      site: "https://chat.deepseek.com",
      session_count: out.length,
      message_count: msgs,
      sessions: out,
    };
    const name = "deepseek_crawl_" + new Date().toISOString().slice(0, 10) + ".json";
    downloadBlob(new Blob([JSON.stringify(bundle, null, 1)], { type: "application/json" }), name);
    console.info(`[ds2m] 完成：${out.length} 会话 / ${msgs} 条消息 → 已下载 ${name}`);
    console.info("[ds2m] 下一步：python deepseek_to_mem.py --import <该文件>");
    window.__ds2m_last = bundle;
    return bundle;
  }

  async function probe() {
    const auth = guessToken();
    console.info("[ds2m] 鉴权来源：", auth ? auth.from : "无（cookie 兜底）");
    try {
      const d = await apiGet("/chat_session/fetch_page", { count: "5", "lte_cursor.updated_at": String(Math.floor(Date.now() / 1000) + 3600), "lte_cursor.pinned": "false" });
      console.info("[ds2m] 会话列表可用，样例字段：", Object.keys((d.chat_sessions && d.chat_sessions[0]) || {}));
      const first = (d.chat_sessions || [])[0];
      if (first) {
        const r = await fetchMessages(String(first.id));
        console.info("[ds2m] 消息字段样例：", Object.keys((r.messages || [])[0] || {}));
        console.info("[ds2m] 消息样例：", JSON.stringify((r.messages || [])[0], null, 1).slice(0, 1500));
        try {
          const e = await apiGet("/download_export_history", {});
          console.info("[ds2m] 官方导出状态：", e.status || "(空)", "url:", e.history_download_url ? "有" : "无");
        } catch (err) { console.warn("[ds2m] 官方导出查询失败：", err.message); }
      }
      return true;
    } catch (e) {
      console.error("[ds2m] 探测失败：", e.message);
      console.error("[ds2m] 如果提示未登录/401：刷新页面确认已登录，或在 Network 面板里复制任一 /api/v0 请求的 Authorization 值，然后执行：");
      console.error('    __ds2mSetToken("<粘贴 Bearer 后面的字符串>")');
      return false;
    }
  }

  function downloadBlob(blob, filename) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 4000);
  }

  window.__ds2mSetToken = (t) => { capturedAuth = String(t).replace(/^Bearer\s+/i, ""); console.info("[ds2m] 已设置 token"); };
  window.ds2m = { official, crawl, probe, listSessions };
  console.info("[ds2m] 已就绪：ds2m.probe() / ds2m.official() / ds2m.crawl({maxChats:20})");
})();
