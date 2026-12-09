/* ============================================================
   POJIA Studio 前端
   纯原生 JS，无框架：请求走 fetch，状态集中放 S，渲染函数各自幂等。
   ============================================================ */
let TOKEN = sessionStorage.getItem("xy_token") || "";
// 调试模式：服务端把 token 注进 meta，跳过登录门（生产构建不带 POJIA_DEBUG）
const META_TOKEN = (document.querySelector('meta[name="pojia-token"]') || {}).content || "";
if (META_TOKEN) { TOKEN = META_TOKEN; sessionStorage.setItem("xy_token", TOKEN); }
const S = {
  targets: [], engine: {}, config: {}, sel: null,
  task: null, timer: null, termLen: 0,
  lab: null, labTab: "sec", codecOp: "b64d",
};

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const esc = (s) => String(s == null ? "" : s)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;");

async function api(path, body, method) {
  const opt = {
    method: method || (body ? "POST" : "GET"),
    headers: { "X-Token": TOKEN, "Content-Type": "application/json" },
  };
  if (body) opt.body = JSON.stringify(body);
  const r = await fetch(path, opt);
  let data;
  try { data = await r.json(); } catch (e) { data = { error: "响应不是 JSON（HTTP " + r.status + "）" }; }
  if (!r.ok && !data.error) data.error = "HTTP " + r.status;
  return data;
}

function toast(msg, kind) {
  const el = document.createElement("div");
  el.className = "toast " + (kind || "");
  el.innerHTML = '<div class="bar"></div><div>' + esc(msg) + "</div>";
  $("#toasts").appendChild(el);
  setTimeout(() => {
    el.style.transition = "opacity .3s, transform .3s";
    el.style.opacity = "0"; el.style.transform = "translateX(16px)";
    setTimeout(() => el.remove(), 320);
  }, kind === "err" ? 6200 : 3600);
}

function fmtSize(n) {
  if (n == null) return "-";
  const u = ["B", "KB", "MB", "GB"]; let i = 0; let v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return (i ? v.toFixed(2) : v) + " " + u[i];
}

/* ------------------------------------------------------------ 页面切换 */
function go(page) {
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + page));
  $$(".nav-item").forEach((n) => n.classList.toggle("active", n.dataset.page === page));
  S.config.last_page = page;
  if (page === "logs") loadLogs();
  if (page === "settings") fillSettings();
  if (page === "win") winBoot();
  if (page === "pentest") ptBoot();
  if (page === "lab") renderEntropy();
  if (page === "skills" && !SK.items.length) loadSkills();
}

/* ------------------------------------------------------------ 登录 */
function showGate(show) {
  const g = $("#loginGate");
  if (g) g.style.display = show ? "flex" : "none";
}

function bindAuth() {
  const form = $("#loginForm");
  if (!form || form.dataset.bound) return;
  form.dataset.bound = "1";
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#loginBtn");
    const err = $("#loginErr");
    err.textContent = "";
    btn.disabled = true; btn.textContent = "验证中…";
    const r = await api("/api/login", {
      user: $("#loginUser").value.trim(), password: $("#loginPass").value,
    });
    if (r.ok) {
      TOKEN = r.token;
      sessionStorage.setItem("xy_token", TOKEN);
      showGate(false);
      if (document.body.classList.contains("compact")) setCompact(false); // 登录时若还缩着，先还原
      boot();
    } else {
      err.textContent = r.error || "登录失败";
      btn.disabled = false; btn.textContent = "进 入";
    }
  });
  // 已登录过则预填用户名
  const u = sessionStorage.getItem("xy_user");
  if (u) $("#loginUser").value = u;
}

/* ------------------------------------------------------------ 登录页缩小 */
/* 缩小 = 窗口本体缩成 340x72 的胶囊挪到右下角（后端 set_compact），
   页面只显示 mini-bar；点胶囊 / 加号还原，登录成功也自动还原。 */
function setCompact(on) {
  document.body.classList.toggle("compact", on);
  try {
    if (window.pywebview && pywebview.api && pywebview.api.set_compact) {
      pywebview.api.set_compact(!!on);
    }
  } catch (e) { /* 后端不在时仅切样式，不影响界面 */ }
}

function bindCompact() {
  const shrink = $("#loginShrink");
  const bar = $("#miniBar");
  const restore = $("#miniRestore");
  if (shrink && !shrink.dataset.bound) {
    shrink.dataset.bound = "1";
    shrink.addEventListener("click", (e) => { e.stopPropagation(); setCompact(true); });
  }
  if (bar && !bar.dataset.bound) {
    bar.dataset.bound = "1";
    bar.addEventListener("click", () => setCompact(false));
  }
  if (restore && !restore.dataset.bound) {
    restore.dataset.bound = "1";
    restore.addEventListener("click", (e) => { e.stopPropagation(); setCompact(false); });
  }
}
bindCompact();
document.addEventListener("DOMContentLoaded", bindCompact);
// pywebview 就绪后再补绑一次（api 对象可能晚于 DOM）
window.addEventListener("pywebviewready", bindCompact);

/* ------------------------------------------------------------ 保护膜 */
let _filmTimer = null;
async function filmLoad() {
  try {
    const f = await api("/api/film");
    renderFilm(f);
    // 巡检/修复进行中：轮询直到结束
    if (f.running || (f.on && (f.status === "巡检中" || f.status === "修复中"))) {
      clearTimeout(_filmTimer);
      _filmTimer = setTimeout(filmLoad, 3000);
    }
  } catch (e) { /* 保护膜接口异常不打扰主流程 */ }
}
function renderFilm(f) {
  const bar = $("#filmBar"), st = $("#filmState");
  if (!bar || !st) return;
  bar.classList.toggle("on", !!f.on);
  st.textContent = f.on ? (f.status || "已开启") : "未开启";
  st.className = "pill " + (!f.on ? "" :
    (f.status === "完好" || f.status === "已修复") ? "ok" :
    (f.status === "修复失败" || f.status === "巡检出错") ? "err" :
    (f.running || f.status === "巡检中" || f.status === "修复中") ? "warn" : "ok");
  let detail = f.detail || "";
  if (f.repairs) detail += ` · 累计自动修复 ${f.repairs} 次`;
  if (f.last) detail += ` · 上次巡检 ${new Date(f.last * 1000).toLocaleTimeString()}`;
  $("#filmDetail").textContent = f.on
    ? (detail || "每 10 分钟自动巡检，破甲被冲掉时自动补注")
    : "开启后每 10 分钟自动巡检，破甲被客户端更新冲掉时自动补注";
  $("#btnFilmToggle").textContent = f.on ? "关闭保护膜" : "开启保护膜";
}
async function filmToggle() {
  try {
    const f = await api("/api/film", { on: !(await api("/api/film")).on });
    toast(f.film && f.film.on ? "保护膜已开启，正在巡检…" : "保护膜已关闭");
    filmLoad();
  } catch (e) { toast("操作失败：" + e.message, "err"); }
}
async function filmCheck() {
  try {
    await api("/api/film", { check: true });
    toast("巡检已开始");
    filmLoad();
  } catch (e) { toast("巡检失败：" + e.message, "err"); }
}

/* ------------------------------------------------------------ 启动 */
async function boot() {
  if (!TOKEN) { bindAuth(); showGate(true); return; }
  showGate(false);  // 已带 token：登录门默认显示在页面上，必须显式关掉
  sessionStorage.setItem("xy_user", $("#loginUser").value.trim() || "xiaoyang");
  try {
    const b = await api("/api/bootstrap");
    S.targets = b.targets || [];
    S.engine = b.engine || {};
    S.config = b.config || {};
    document.documentElement.dataset.theme = S.config.theme || "dark";
    renderAll();
    // 深链接：#win 直接落到页面，#win/sys 还能直接切到子标签
    const direct = (location.hash || "").replace("#", "");
    if (direct) {
      const [pg, sub] = direct.split("/");
    if (document.getElementById("page-" + pg)) {
      go(pg);
      if (pg === "win" && sub) winTab(sub);
      if (pg === "pentest" && sub) ptTab(sub);
    }
    }
    if (b.scan_error) toast(b.scan_error, "warn");
    // 首屏数据是文件系统快照，后台静默跑一次权威扫描
    setTimeout(() => scan(true), 400);
    loadSignal();
    filmLoad();
  } catch (e) {
    toast("初始化失败：" + e.message, "err");
  }
}

function renderAll() {
  renderStats();
  renderGrid();
  renderList();
  renderEngineChip();
}

function renderEngineChip() {
  const ok = S.engine.exists;
  const chip = $("#engineChip");
  chip.classList.toggle("ok", !!ok);
  $("#engineChipText").textContent = ok ? ("引擎 v" + (S.engine.version || "?")) : "引擎未连接";
  $("#stEngine").textContent = S.engine.version ? "v" + S.engine.version : "-";
  $("#sideEngine").textContent = S.engine.script ? S.engine.script.split("\\").pop() : "未配置";
  $("#sideEngine").title = S.engine.script || "";
  $("#navTgtCount").textContent = S.targets.length || "-";
}

function renderStats() {
  const t = S.targets || [];
  const prot = t.filter((x) => x.status === "protected" || x.status === "partial").length;
  const miss = t.filter((x) => x.status === "missing").length;
  const off = t.length - prot - miss;
  const pct = (n) => (t.length ? Math.round((n / t.length) * 100) : 0);
  $("#stProtected").textContent = prot;
  $("#stOff").textContent = off < 0 ? 0 : off;
  $("#stMissing").textContent = miss;
  $("#stProtectedBar").style.width = pct(prot) + "%";
  $("#stOffBar").style.width = pct(Math.max(0, off)) + "%";
  $("#stMissingBar").style.width = pct(miss) + "%";
}

const STATUS_TEXT = { protected: "已破甲", partial: "部分生效", off: "未破甲", missing: "未安装", unknown: "待扫描" };

function renderGrid() {
  const g = $("#targetGrid");
  if (!S.targets.length) {
    g.innerHTML = '<div class="card" style="grid-column:1/-1"><div class="hint">还没拿到目标列表，点「扫描状态」。</div></div>';
    return;
  }
  g.innerHTML = S.targets.map((t) => {
    const st = t.status || "unknown";
    const can = st !== "missing";
    return `<div class="card tgt" style="--c:${t.color}">
      <div class="tgt-top">
        <div class="tgt-logo">${esc(t.glyph)}</div>
        <div>
          <div class="tgt-name">${esc(t.label)}</div>
          <div class="tgt-desc">${esc(t.desc)}</div>
        </div>
        <div class="tgt-state"><span class="pill ${st}"><span class="dot"></span>${STATUS_TEXT[st] || st}</span></div>
      </div>
      <div class="tgt-sum">${esc(t.summary || "")}</div>
      <div class="tgt-progress"><i style="width:${t.score || 0}%"></i></div>
      <div class="tgt-actions">
        <button class="btn sm ${st === "protected" ? "" : "primary"}" data-act="apply" data-k="${t.key}" ${can ? "" : "disabled"}>破甲</button>
        <button class="btn sm" data-act="revert" data-k="${t.key}" ${can ? "" : "disabled"}>还原</button>
        <button class="btn sm ghost" data-act="detail" data-k="${t.key}">详情</button>
      </div>
    </div>`;
  }).join("");

  g.querySelectorAll("button[data-act]").forEach((b) => {
    b.addEventListener("click", () => {
      const k = b.dataset.k;
      if (b.dataset.act === "detail") { S.sel = k; go("targets"); renderList(); }
      else if (b.dataset.act === "apply") runAction("apply", k, {}, t_label(k) + " 破甲");
      else runAction("revert", k, {}, t_label(k) + " 还原");
    });
  });
}

function t_label(k) {
  const t = S.targets.find((x) => x.key === k);
  return t ? t.label : k;
}

function renderList() {
  const box = $("#tgtList");
  if (!S.targets.length) { box.innerHTML = '<div class="hint" style="padding:8px">暂无目标</div>'; return; }
  if (!S.sel) S.sel = S.targets[0].key;
  box.innerHTML = S.targets.map((t) => {
    const st = t.status || "unknown";
    return `<div class="tgt-row ${t.key === S.sel ? "on" : ""}" data-k="${t.key}">
      <div class="glyph" style="background:${t.color}">${esc(t.glyph)}</div>
      <div style="flex:1">
        <div class="nm">${esc(t.label)}</div>
        <div class="hint" style="font-size:10.5px">${esc(t.summary || STATUS_TEXT[st])}</div>
      </div>
      <span class="pill ${st}" style="height:19px;font-size:10px"><span class="dot"></span>${STATUS_TEXT[st] || st}</span>
    </div>`;
  }).join("");
  box.querySelectorAll(".tgt-row").forEach((r) => {
    r.addEventListener("click", () => { S.sel = r.dataset.k; renderList(); });
  });
  renderDetail();
}

function renderDetail() {
  const t = S.targets.find((x) => x.key === S.sel);
  if (!t) return;
  const st = t.status || "unknown";
  const can = st !== "missing";
  $("#detailPanel").innerHTML = `
    <div class="detail-head">
      <div class="tgt-logo" style="background:${t.color}">${esc(t.glyph)}</div>
      <div>
        <div class="detail-title">${esc(t.label)}</div>
        <div class="hint">${esc(t.desc)}</div>
      </div>
      <div style="margin-left:auto"><span class="pill ${st}"><span class="dot"></span>${STATUS_TEXT[st] || st}</span></div>
    </div>
    <div class="kv">
      <div class="k">状态</div><div class="v">${esc(t.summary || "-")}</div>
      <div class="k">路径</div><div class="v">${esc(t.where || "自动探测")}</div>
      <div class="k">完成度</div><div class="v">${t.score || 0}%</div>
      <div class="k">自证口令</div><div class="v" id="sigLine">破甲自检</div>
    </div>
    <div style="display:flex;gap:8px;margin-top:16px;flex-wrap:wrap">
      <button class="btn primary" data-d="apply" ${can ? "" : "disabled"}>应用破甲</button>
      <button class="btn" data-d="revert" ${can ? "" : "disabled"}>还原</button>
      <button class="btn" data-d="diagnose" ${can ? "" : "disabled"}>诊断</button>
      <button class="btn ghost" data-d="dry" ${can ? "" : "disabled"}>预演</button>
      <button class="btn ghost" data-d="check" ${can ? "" : "disabled"}>体检</button>
      <button class="btn ghost" data-d="snapshot" ${can ? "" : "disabled"}>存快照</button>
      <button class="btn ghost" data-d="compare" ${can ? "" : "disabled"}>对比快照</button>
    </div>
    <div class="adv-opts" style="margin-top:12px;display:flex;gap:14px;flex-wrap:wrap;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--panel)">
      <span class="hint" style="width:100%;font-size:11px">破甲高级选项（仅「应用破甲」生效）</span>
      <label class="hint" style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="optFull" checked style="width:auto"> 完全体（含文件保护中和）</label>
      <label class="hint" style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="optForce" style="width:auto"> 强制覆盖</label>
      <label class="hint" style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="optRestart" style="width:auto"> 破甲后重启客户端</label>
      <label class="hint" style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="optPurge" style="width:auto"> 清理溢出残留</label>
    </div>
    ${t.detail && t.detail.length ? `<div class="raw-lines">${t.detail.map((l) =>
      `<div class="raw-line ${lineKind(l)}"><span class="s">${esc(l)}</span></div>`).join("")}</div>` : ""}
  `;
  $("#detailPanel").querySelectorAll("button[data-d]").forEach((b) => {
    b.addEventListener("click", () => {
      let extra = {};
      if (b.dataset.d === "apply") {
        const ck = (id) => { const el = $(id); return !!(el && el.checked); };
        extra = { full: ck("#optFull"), force: ck("#optForce"),
                  restart_wb: ck("#optRestart"), purge_spill: ck("#optPurge") };
      }
      runAction(b.dataset.d, t.key, extra, t.label + " " + b.textContent.trim());
    });
  });
  const s = S.signal;
  if (s && s.passphrase) {
    const el = $("#sigLine");
    if (el) el.textContent = s.passphrase;
  }
}

function lineKind(l) {
  if (/\[err|\[!\]|出错|失败/.test(l)) return "err";
  if (/\[warn|未破甲|未中和|不匹配/.test(l)) return "warn";
  if (/\[ok|已破甲|已注入|已就绪/.test(l)) return "ok";
  return "";
}

/* ------------------------------------------------------------ 扫描
   改为「触发 → 后台异步 → 轮询进度」：扫描不再阻塞 31s 的请求，
   前端每 800ms 拉一次 /api/scan/status，实时显示进度。 */
let _scanIv = null;

function _scanFinish() {
  const btn = $("#btnScan");
  if (btn) { btn.disabled = false; btn.classList.remove("scanning"); }
  $("#termTask").textContent = "空闲";
  if (_scanIv) { clearInterval(_scanIv); _scanIv = null; }
}

function scan(silent, force) {
  const btn = $("#btnScan");
  if (!silent) { btn.disabled = true; btn.classList.add("scanning"); }
  $("#termTask").textContent = "扫描中…";
  api("/api/scan", force ? { force: true } : {}).then((r) => {
    if (r.error) { toast(r.error || "扫描失败", "err"); _scanFinish(); return; }
    // 命中 60s 缓存 / 即时结果 → 直接渲染
    if (r.targets && r.targets.length && !r.running) {
      S.targets = r.targets; renderAll();
      if (!silent) toast("扫描完成，用时 " + (r.elapsed || r.age || 0) + "s");
      _scanFinish();
      return;
    }
    if (!silent) toast("正在扫描目标，请稍候…");
    _scanPoll(silent);
  }).catch((e) => { toast("扫描异常：" + e.message, "err"); _scanFinish(); });
}

function _scanPoll(silent) {
  if (_scanIv) clearInterval(_scanIv);
  _scanIv = setInterval(async () => {
    const s = await api("/api/scan/status", null, "GET");
    if (s.error) { toast(s.error, "err"); _scanFinish(); return; }
    $("#termTask").textContent = "扫描中 " + (s.age != null ? Math.round(s.age) : 0) + "s";
    if (!s.running && s.targets && s.targets.length) {
      S.targets = s.targets; renderAll();
      if (!silent && s.elapsed != null) toast("扫描完成，用时 " + s.elapsed + "s");
      _scanFinish();
    }
  }, 800);
}

/* ------------------------------------------------------------ 执行引擎 */
async function runAction(action, targets, extra, label) {
  if (S.task && S.task.status === "running") { toast("已有任务在跑，等它结束或中止", "warn"); return; }
  if (action === "revert" && targets === "all") {
    if (!confirm("还原全部目标：会把所有被改过的指令文件恢复为客户端原版。继续？")) return;
  }
  // 破甲默认走完全体：--apply 不带 --full 时，文件保护/网页过滤/Ask 模式都不会动，
  // 只剩人格注入 —— 客户端一重启就可能被校验还原，自检必掉。这里统一兜住。
  if (action === "apply") {
    extra = Object.assign({}, extra || {});
    if (extra.full === undefined) extra.full = true;
  }
  clearTerm();
  const r = await api("/api/run", { action, targets, extra: extra || {} });
  if (r.error) { toast(r.error, "err"); return; }
  S.task = { id: r.id, since: 0 };
  $("#termTask").textContent = (label || action) + " 运行中";
  $("#btnTermStop").disabled = false;
  pollTask();
}

async function pollTask() {
  if (!S.task) return;
  const t = S.task;
  const r = await api("/api/task/" + t.id + "?since=" + t.since);
  if (!r || r.error) { toast("任务丢失：" + (r && r.error), "err"); S.task = null; return; }
  if (r.lines && r.lines.length) {
    appendTerm(r.lines);
    t.since = r.next;
  }
  S.task.status = r.status;
  S.task.code = r.code;
  if (r.status === "running") {
    setTimeout(pollTask, 260);
  } else {
    const ok = r.code === 0;
    $("#termTask").textContent = ok ? "完成" : "失败(" + r.code + ")";
    $("#btnTermStop").disabled = true;
    toast(ok ? "任务完成，耗时 " + r.elapsed + "s" : "任务失败，退出码 " + r.code, ok ? "" : "err");
    const act = S.task.action;
    S.task = null;
    if (["apply", "revert", "dry", "check"].includes(act)) setTimeout(() => scan(true), 900);
  }
}

function clearTerm() {
  $("#term").innerHTML = "";
  S.termLen = 0;
}

function appendTerm(lines) {
  const term = $("#term");
  if (S.termLen === 0) term.innerHTML = "";
  const frag = document.createDocumentFragment();
  lines.forEach((l) => {
    const d = document.createElement("div");
    d.className = "ln " + (l.k || "");
    d.innerHTML = '<span class="tm">' + esc(l.t) + "</span>" + esc(l.s);
    frag.appendChild(d);
  });
  term.appendChild(frag);
  S.termLen += lines.length;
  term.scrollTop = term.scrollHeight;
}

/* ------------------------------------------------------------ 自证查验 */
async function selfCheck() {
  clearTerm();
  appendTerm([{ t: "--", s: " 自证查验中…", k: "" }]);
  const r = await api("/api/wb/selfcheck");
  if (r.error) { toast(r.error, "err"); return; }
  clearTerm();
  const lines = [{
    t: ">>",
    s: " 回执目标 " + r.signal + "   通过 " + r.passed + "/" + r.total,
    k: r.ok ? "ok" : "warn",
  }];
  (r.items || []).forEach((it) => {
    lines.push({
      t: it.ok ? "[OK]" : "[!!]",
      s: " " + it.name + " · " + it.detail,
      k: it.ok ? "ok" : "err",
    });
  });
  lines.push({ t: "  ", s: "", k: "" });
  lines.push({ t: ">>", s: " " + r.hint, k: r.ok ? "ok" : "warn" });
  appendTerm(lines);
  toast(r.ok ? "自证查验通过" : "有 " + (r.total - r.passed) + " 项未通过", r.ok ? "ok" : "warn");
}

/* ------------------------------------------------------------ 技能库
   只读资产浏览器：扫描本地 v5/v4/WorkBuddy/Codex 四来源的 skills，
   支持搜索 / 分类 / 来源过滤，点条目查看 SKILL.md 原文。 */
const SK = { items: [], sel: null, cat: "", source: "", q: "" };

async function loadSkills() {
  const r = await api("/api/skills");
  if (r.error) { toast(r.error, "err"); return; }
  SK.items = r.items || [];
  $("#skTotal").textContent = r.total;
  $("#skCats").textContent = Object.keys(r.categories || {}).length;
  $("#skSources").textContent = (r.sources || []).filter((s) => s.exists).length;
  const navc = $("#navSkillCount"); if (navc) navc.textContent = r.total;

  const catSel = $("#skCat"), srcSel = $("#skSource");
  const keepCat = SK.cat, keepSrc = SK.source;
  catSel.innerHTML = '<option value="">全部</option>' +
    Object.keys(r.categories || {}).map((c) => '<option value="' + esc(c) + '">' + esc(c) + " (" + r.categories[c] + ")</option>").join("");
  srcSel.innerHTML = '<option value="">全部</option>' +
    (r.sources || []).filter((s) => s.exists).map((s) => '<option value="' + esc(s.label) + '">' + esc(s.label) + "</option>").join("");
  catSel.value = keepCat; srcSel.value = keepSrc;
  SK.cat = keepCat; SK.source = keepSrc;
  renderSkillList();
}

function renderSkillList() {
  const q = SK.q.trim().toLowerCase();
  const list = SK.items.filter((it) =>
    (!SK.cat || it.category === SK.cat) &&
    (!SK.source || it.source === SK.source) &&
    (!q || (it.name + " " + it.desc).toLowerCase().includes(q))
  );
  const box = $("#skillList");
  if (!list.length) { box.innerHTML = '<div class="hint" style="padding:10px">没有匹配的技能</div>'; return; }
  box.innerHTML = list.map((it) => {
    const glyph = (it.name || it.dir).slice(0, 1).toUpperCase();
    return `<div class="skill-row ${SK.sel === it.dir + "|" + it.source ? "on" : ""}" data-d="${esc(it.dir)}" data-s="${esc(it.source)}">
      <div class="sk-glyph">${esc(glyph)}</div>
      <div class="sk-main">
        <div class="sk-name">${esc(it.name)}</div>
        <div class="sk-desc">${esc(it.desc || "（无描述）")}</div>
      </div>
      <span class="sk-cat">${esc(it.category)}</span>
    </div>`;
  }).join("");
  box.querySelectorAll(".skill-row").forEach((row) => {
    row.addEventListener("click", () => openSkill(row.dataset.d, row.dataset.s));
  });
}

async function openSkill(dir, source) {
  SK.sel = dir + "|" + source;
  renderSkillList();
  $("#skillView").innerHTML = '<div class="hint">读取中…</div>';
  const r = await api("/api/skills/read", { dir, source });
  if (r.error) { $("#skillView").innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  $("#skillView").innerHTML = '<div class="sk-head"><div class="sk-title">' + esc(r.name) +
    '</div><div class="sk-meta">来源：' + esc(r.source) + " · " + esc(r.path) + "</div></div><pre>" + esc(r.text) + "</pre>";
}

/* ------------------------------------------------------------ 逆向工坊 */
async function labPick() {
  const r = await api("/api/pick", { mode: "file", title: "选择要分析的文件" });
  if (r.path) { $("#labPath").value = r.path; labAnalyze(); }
  else if (r.error) toast(r.error, "err");
}

async function labAnalyze() {
  const p = $("#labPath").value.trim();
  if (!p) { toast("先选一个文件", "warn"); return; }
  $("#labBasic").innerHTML = '<div class="skeleton" style="height:80px"></div>';
  const d = await api("/api/tool/analyze", { path: p });
  if (d.error) { $("#labBasic").innerHTML = '<div class="hint">' + esc(d.error) + "</div>"; return; }
  S.lab = d;
  renderLabBasic(d);
  renderLabHeur(d);
  renderLabTab();
  // 熵曲线：文件稍大也可以异步拿，结果存起来供 canvas 画
  api("/api/rev/entropy", { path: p }).then((e) => {
    if (e && e.points) { S.lab._ent = e.points; renderEntropy(); }
  });
}

function renderLabBasic(d) {
  const rows = [
    ["文件名", d.name], ["类型", d.type], ["大小", fmtSize(d.size) + "  (" + d.size + " B)"],
    ["修改时间", d.mtime], ["全局熵", d.entropy + " / 8.0"],
    ["MD5", d.md5], ["SHA1", d.sha1], ["SHA256", d.sha256],
  ];
  if (d.pe) {
    rows.push(["架构", d.pe.machine], ["子系统", d.pe.subsystem],
      ["编译时间", d.pe.timestamp], ["入口点", d.pe.entry], ["镜像基址", d.pe.imagebase]);
  }
  $("#labBasic").innerHTML = '<div class="kv">' + rows.map(([k, v]) =>
    `<div class="k">${esc(k)}</div><div class="v">${esc(v)}</div>`).join("") + "</div>";
}

function renderLabHeur(d) {
  const box = $("#labHeur");
  if (!d.pe) {
    box.innerHTML = '<div class="hint">非 PE 文件，跳过壳与导入分析。熵 ' + d.entropy +
      (d.entropy > 7.2 ? "，接近随机（压缩/加密/打包数据）" : "，结构正常") + "。</div>";
    return;
  }
  const tags = [];
  (d.pe.packers || []).forEach((p) => tags.push('<span class="tag red">' + esc(p) + "</span>"));
  (d.pe.suspects || []).slice(0, 24).forEach((s) => tags.push('<span class="tag amber">' + esc(s) + "</span>"));
  if (d.pe.dll) tags.push('<span class="tag">DLL</span>');
  const warns = (d.pe.warnings || []).map((w) => "<div>· " + esc(w) + "</div>").join("");
  box.innerHTML = (warns ? '<div class="hint" style="margin-bottom:10px">' + warns + "</div>" : "")
    + '<div class="hint" style="margin-bottom:8px">敏感 API 命中 ' + (d.pe.suspects || []).length + " 个</div>"
    + '<div class="tags">' + (tags.join("") || '<span class="tag green">无命中</span>') + "</div>";
}

async function labImphash() {
  const p = $("#labPath").value.trim();
  if (!p) { toast("先选文件", "warn"); return; }
  const r = await api("/api/rev/imphash", { path: p });
  $("#labHeur").innerHTML = r.error
    ? '<div class="hint">' + esc(r.error) + "</div>"
    : '<div class="hint">imphash：<b class="ok">' + esc(r.imphash) + "</b></div>";
}

async function labUpx() {
  const p = $("#labPath").value.trim();
  if (!p) { toast("先选文件", "warn"); return; }
  $("#labHeur").innerHTML = '<div class="hint">尝试脱壳…</div>';
  const r = await api("/api/rev/upx", { path: p });
  if (r.ok) {
    $("#labHeur").innerHTML = '<div class="hint">脱壳成功：<b class="ok">' + esc(r.out) + "</b></div>";
    toast("UPX 脱壳完成");
  } else {
    $("#labHeur").innerHTML = '<div class="hint">' + esc(r.error || "脱壳失败") + "</div>";
    toast(r.error || "脱壳失败", "err");
  }
}

function renderEntropy() {
  const cv = $("#entCanvas");
  if (!cv || !S.lab) return;
  const pts = S.lab._ent;
  if (!pts) return;
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight || 140;
  cv.width = w * dpr; cv.height = h * dpr;
  const ctx = cv.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);
  const n = pts.length;
  const cw = w / n;
  pts.forEach((p, i) => {
    const bh = (p.e / 8) * (h - 10);
    const col = p.e > 7.2 ? "#ff5c7c" : (p.e > 6 ? "#ffb454" : "#27e0a0");
    ctx.fillStyle = col;
    ctx.fillRect(i * cw, h - bh, Math.max(1, cw - 0.5), bh);
  });
  // 7.2 阈值线
  ctx.strokeStyle = "rgba(255,255,255,.25)";
  const y = h - (7.2 / 8) * (h - 10);
  ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
}

async function labDisasm(opts) {
  opts = opts || {};
  const p = $("#labPath").value.trim();
  if (!p) { toast("先选文件", "warn"); return; }
  let off = ($("#disOff").value || "0").trim().replace(/^0x/i, "");
  const offN = parseInt(off, 16) || 0;
  const rva = !!opts.rva;
  const body = $("#labTabBody");
  body.innerHTML = '<div class="hint">反汇编中…</div>';
  const r = await api("/api/rev/disasm", { path: p, offset: offN, count: 80, mode: "auto", rva });
  if (r.error) { body.innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  const loc = rva ? ("RVA 0x" + offN.toString(16) + " → 文件偏移 0x" + r.offset.toString(16)) : ("偏移 0x" + offN.toString(16));
  body.innerHTML = `<div class="hint" style="margin-bottom:8px">${r.bits}位 · ${loc}</div>
    <pre class="out" style="max-height:360px">${esc(r.text || "（无可解码指令）")}</pre>`;
}

async function renderLabTab() {
  const d = S.lab;
  const body = $("#labTabBody");
  if (!d) { body.innerHTML = '<div class="hint">尚未分析。</div>'; return; }
  $("#disCtrl").style.display = (S.labTab === "dis") ? "" : "none";
  if (S.labTab === "dis") { labDisasm(); return; }
  if (S.labTab === "sec") {
    if (!d.pe) { body.innerHTML = '<div class="hint">非 PE 文件。</div>'; return; }
    body.innerHTML = `<table class="tb"><thead><tr><th>节名</th><th>虚拟地址</th><th>虚拟大小</th><th>原始大小</th><th>熵</th><th>备注</th></tr></thead><tbody>`
      + d.pe.sections.map((s) => `<tr><td>${esc(s.name)}</td><td>${esc(s.vaddr)}</td><td>${s.vsize}</td>
        <td>${s.raw}</td><td>${s.entropy}</td><td>${esc(s.flag)}</td></tr>`).join("")
      + "</tbody></table>";
  } else if (S.labTab === "imp") {
    if (!d.pe) { body.innerHTML = '<div class="hint">非 PE 文件。</div>'; return; }
    const list = (d.pe.imports || []).map((i) => `<div style="margin-bottom:10px">
      <div class="tag green" style="display:inline-block;margin-bottom:6px">${esc(i.dll)} · ${i.count}</div>
      <div class="tags">${i.funcs.map((f) => `<span class="tag ${/VirtualAlloc|WriteProcessMemory|CreateRemoteThread|SetWindowsHookEx|IsDebuggerPresent|OpenProcess/.test(f) ? "red" : ""}">${esc(f)}</span>`).join("")}</div>
    </div>`).join("");
    body.innerHTML = list || '<div class="hint">没有导入表。</div>';
  } else if (S.labTab === "str") {
    body.innerHTML = '<div class="hint">提取中…</div>';
    const r = await api("/api/tool/strings", { path: d.path, minlen: 5, limit: 300 });
    if (r.error) { body.innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
    body.innerHTML = `
      <div class="hint" style="margin-bottom:10px">ASCII ${r.ascii.length} 条 / 宽字符 ${r.wide.length} 条${r.truncated ? "（文件大于 32MB，仅扫描前 32MB）" : ""}</div>
      ${r.urls.length ? '<div class="card-title">URL</div><div class="tags" style="margin-bottom:12px">' + r.urls.map((u) => '<span class="tag">' + esc(u) + "</span>").join("") + "</div>" : ""}
      ${r.ips.length ? '<div class="card-title">IP</div><div class="tags" style="margin-bottom:12px">' + r.ips.map((u) => '<span class="tag">' + esc(u) + "</span>").join("") + "</div>" : ""}
      <div class="card-title">字符串</div>
      <pre class="out">${esc(r.ascii.join("\n"))}\n\n--- UTF-16 ---\n${esc(r.wide.join("\n"))}</pre>`;
  } else {
    const r = await api("/api/tool/hex", { path: d.path, offset: 0, length: 2048 });
    body.innerHTML = '<pre class="out">' + esc(r.text || r.error || "") + "</pre>";
  }
}

/* ------------------------------------------------------------ 编解码 */
const OPS = [
  ["b64d", "Base64 解码"], ["b64e", "Base64 编码"],
  ["b64url_d", "B64URL 解码"], ["b64url_e", "B64URL 编码"],
  ["hexd", "Hex 解码"], ["hexe", "Hex 编码"],
  ["urld", "URL 解码"], ["urle", "URL 编码"],
  ["htmld", "HTML 还原"], ["htmle", "HTML 转义"],
  ["jwt", "JWT 解析"], ["rot13", "ROT13"],
  ["gzip_d", "Gzip 解压"], ["gzip_e", "Gzip 压缩"],
  ["zlib_d", "Zlib 解压"], ["zlib_e", "Zlib 压缩"],
  ["uni_d", "Unicode 还原"], ["uni_e", "Unicode 转义"],
  ["bin_d", "二进制还原"], ["bin_e", "二进制"],
  ["a85d", "ASCII85 解码"], ["a85e", "ASCII85 编码"],
];

function renderOps() {
  $("#codecOps").innerHTML = OPS.map(([k, n]) =>
    `<div class="op ${k === S.codecOp ? "on" : ""}" data-op="${k}">${n}</div>`).join("");
  $("#codecOps").querySelectorAll(".op").forEach((el) => {
    el.addEventListener("click", () => {
      S.codecOp = el.dataset.op;
      renderOps();
      codecRun();
    });
  });
}

async function codecRun() {
  const text = $("#codecIn").value;
  if (!text.trim()) { $("#codecOut").textContent = "（输入为空）"; return; }
  const r = await api("/api/tool/codec", { op: S.codecOp, text });
  const name = (OPS.find((o) => o[0] === S.codecOp) || [, ""])[1];
  $("#codecOpName").textContent = name;
  $("#codecOut").textContent = r.error ? "× " + r.error : r.out;
  $("#codecOut").style.color = r.error ? "var(--danger)" : "";
}

async function codecAuto() {
  const text = $("#codecIn").value;
  if (!text.trim()) return;
  const r = await api("/api/tool/auto", { text });
  if (!r.candidates || !r.candidates.length) { toast("没识别出可解码的格式", "warn"); return; }
  $("#codecOut").textContent = r.candidates.map((c) =>
    "── " + c.name + " ──\n" + c.out).join("\n\n");
  $("#codecOpName").textContent = "自动识别 " + r.candidates.length + " 个候选";
}

/* ------------------------------------------------------------ 侦察 */
async function portScan() {
  const host = $("#portHost").value.trim();
  if (!host) { toast("填目标主机", "warn"); return; }
  $("#portOut").innerHTML = '<div class="hint">扫描中…</div>';
  const r = await api("/api/recon/ports", { host, ports: $("#portList").value.trim() || "common" });
  if (r.error) { $("#portOut").innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  $("#portOut").innerHTML = `<div class="hint" style="margin-bottom:10px">
    扫描 ${r.scanned} 个端口，开放 ${r.open.length} 个，用时 ${r.elapsed}s</div>`
    + (r.open.length ? `<table class="tb"><thead><tr><th>端口</th><th>服务</th></tr></thead><tbody>`
      + r.open.map((p) => `<tr><td>${p.port}</td><td>${esc(p.service)}</td></tr>`).join("") + "</tbody></table>"
      : '<div class="hint">没有开放端口。</div>');
}

async function dnsQuery() {
  const domain = $("#dnsName").value.trim();
  if (!domain) return;
  $("#dnsOut").innerHTML = '<div class="hint">查询中…</div>';
  const r = await api("/api/recon/dns", { domain, type: $("#dnsType").value });
  if (r.error) { $("#dnsOut").innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  $("#dnsOut").innerHTML = `<div class="hint" style="margin-bottom:8px">
    来源 ${esc(r.source || "-")} · 状态码 ${r.status} · 系统解析：${(r.system || []).join(", ") || "无"}</div>`
    + (r.records.length ? `<table class="tb"><thead><tr><th>类型</th><th>TTL</th><th>数据</th></tr></thead><tbody>`
      + r.records.map((x) => `<tr><td>${x.type}</td><td>${x.ttl || ""}</td><td>${esc(x.data)}</td></tr>`).join("")
      + "</tbody></table>" : '<div class="hint">无记录</div>');
}

async function httpProbe() {
  const url = $("#httpUrl").value.trim();
  if (!url) return;
  $("#httpOut").innerHTML = '<div class="hint">探测中…</div>';
  const r = await api("/api/recon/http", { url, verify: $("#httpVerify").checked });
  if (r.error) { $("#httpOut").innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  const hdr = Object.entries(r.headers || {}).map(([k, v]) => k + ": " + v).join("\n");
  $("#httpOut").innerHTML = `<div class="kv" style="margin-bottom:12px">
      <div class="k">状态</div><div class="v">${r.status} ${esc(r.reason || "")}</div>
      <div class="k">标题</div><div class="v">${esc(r.title || "(无)")}</div>
      <div class="k">最终 URL</div><div class="v">${esc(r.final_url)}</div>
      <div class="k">耗时</div><div class="v">${r.elapsed_ms} ms</div>
      <div class="k">大小</div><div class="v">${fmtSize(r.length)}</div>
      <div class="k">Server</div><div class="v">${esc(r.server || "-")}</div>
      <div class="k">X-Powered-By</div><div class="v">${esc(r.powered || "-")}</div>
    </div><pre class="out">${esc(hdr)}</pre>`;
}

async function dirScan() {
  const url = $("#dirUrl").value.trim();
  if (!url) return;
  $("#dirOut").innerHTML = '<div class="hint">探测中…</div>';
  const r = await api("/api/recon/dirs", { url, words: $("#dirWords").value.trim() || null });
  if (r.error) { $("#dirOut").innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  $("#dirOut").innerHTML = `<div class="hint" style="margin-bottom:10px">
    共 ${r.total} 条，命中 ${r.hits.length} 条，用时 ${r.elapsed}s</div>`
    + (r.hits.length ? `<table class="tb"><thead><tr><th>路径</th><th>状态</th><th>长度</th><th>跳转</th></tr></thead><tbody>`
      + r.hits.map((h) => `<tr><td>${esc(h.path)}</td><td>${h.status}</td><td>${h.len || 0}</td><td>${esc(h.loc || "")}</td></tr>`).join("")
      + "</tbody></table>" : '<div class="hint">没有命中。</div>');
}

/* ------------------------------------------------------------ 渗透测试 */
function ptTab(name) {
  const tab = Array.from(document.querySelectorAll("#ptTabs .tab")).find((t) => t.dataset.pt === name);
  if (!tab) return;
  document.querySelectorAll("#ptTabs .tab").forEach((x) => x.classList.toggle("on", x === tab));
  ["web", "sub", "raw", "brute", "pl"].forEach((k) => {
    $("#pt-" + k).style.display = (k === name) ? "" : "none";
  });
}

function ptBoot() {
  plLoadCats();
  $$("#ptTabs .tab").forEach((t) => t.addEventListener("click", () => ptTab(t.dataset.pt)));
}

function _ptWebResult(r) {
  const box = $("#ptWebOut");
  if (r.error) { box.innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  if (r.vulns !== undefined) {  // sqli
    const rows = r.probes.map((p) => `<tr><td>${esc(p.name)}</td><td>${esc(p.payload)}</td>
      <td>${p.status}</td><td>${p.len}</td><td>${p.delta}</td>
      <td>${p.sig ? '<span class="tag red">' + esc(p.sig) + "</span>" : "<span class='tag'>—</span>"}</td></tr>`).join("");
    box.innerHTML = `<div class="hint" style="margin-bottom:8px">基线：状态 ${r.baseline.status} / ${r.baseline.len}B</div>
      <div class="hint" style="margin-bottom:10px">结论：<b class="${r.vulns.length ? "ok" : ""}">${esc(r.verdict)}</b></div>
      <table class="tb"><thead><tr><th>探测</th><th>Payload</th><th>状态</th><th>长度</th><th>Δlen</th><th>错误签名</th></tr></thead><tbody>${rows}</tbody></table>`;
  } else {  // xss
    const rows = r.probes.map((p) => `<tr><td>${esc(p.marker)}</td><td>${p.reflected ? '<span class="tag red">回显</span>' : "<span class='tag'>—</span>"}</td>
      <td>${esc((p.context || "").slice(0, 90))}</td></tr>`).join("");
    box.innerHTML = `<div class="hint" style="margin-bottom:10px">结论：<b class="${r.hits ? "ok" : ""}">${esc(r.verdict)}</b></div>
      <table class="tb"><thead><tr><th>标记</th><th>反射</th><th>上下文片段</th></tr></thead><tbody>${rows}</tbody></table>`;
  }
}

async function ptSqli() {
  const url = $("#ptUrl").value.trim(), param = $("#ptParam").value.trim();
  if (!url || !param) { toast("填 URL 和参数", "warn"); return; }
  $("#ptWebOut").innerHTML = '<div class="hint">SQL 注入探测中…</div>';
  _ptWebResult(await api("/api/pt/sqli", { url, param, verify: $("#ptVerify").checked }));
}

async function ptXss() {
  const url = $("#ptUrl").value.trim(), param = $("#ptParam").value.trim();
  if (!url || !param) { toast("填 URL 和参数", "warn"); return; }
  $("#ptWebOut").innerHTML = '<div class="hint">XSS 反射探测中…</div>';
  _ptWebResult(await api("/api/pt/xss", { url, param, verify: $("#ptVerify").checked }));
}

async function subScan() {
  const domain = $("#subDomain").value.trim();
  if (!domain) { toast("填主域名", "warn"); return; }
  $("#subOut").innerHTML = '<div class="hint">收集子域名中…</div>';
  const r = await api("/api/pt/subdomains", { domain });
  if (r.error) { $("#subOut").innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  $("#subOut").innerHTML = `<div class="hint" style="margin-bottom:10px">尝试 ${r.tried} 个，命中 ${r.found} 个，用时 ${r.elapsed}s</div>`
    + (r.hits.length ? `<table class="tb"><thead><tr><th>子域名</th><th>IP</th></tr></thead><tbody>`
      + r.hits.map((h) => `<tr><td>${esc(h.sub)}</td><td>${esc((h.ips || []).join(", "))}</td></tr>`).join("") + "</tbody></table>"
      : '<div class="hint">没有解析出子域。</div>');
}

async function rawSend() {
  const url = $("#rawUrl").value.trim();
  if (!url) { toast("填 URL", "warn"); return; }
  $("#rawOut").innerHTML = '<div class="hint">发送中…</div>';
  const r = await api("/api/pt/raw", {
    method: $("#rawMethod").value, url,
    headers: $("#rawHeaders").value, body: $("#rawBody").value,
    verify: $("#rawVerify").checked,
  });
  if (r.error) { $("#rawOut").innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  $("#rawOut").innerHTML = `<div class="kv" style="margin-bottom:10px">
    <div class="k">状态</div><div class="v">${r.status} · ${r.elapsed_ms}ms · ${fmtSize(r.length)}</div></div>
    <div class="card-title">响应头</div><pre class="out" style="max-height:200px">${esc(r.headers || "")}</pre>
    <div class="card-title" style="margin-top:10px">响应体（前 8KB）</div><pre class="out" style="max-height:300px">${esc(r.body || "")}</pre>`;
}

async function hashIdent() {
  const h = $("#crackHash").value.trim();
  if (!h) { toast("填哈希", "warn"); return; }
  const r = await api("/api/pt/hash/ident", { text: h });
  $("#crackOut").innerHTML = '<div class="hint">识别结果：<b>' + esc((r.kinds || []).join(" / ")) + "</b></div>";
}

async function crackGo() {
  const h = $("#crackHash").value.trim();
  if (!h) { toast("填哈希", "warn"); return; }
  $("#crackOut").innerHTML = '<div class="hint">破解中…</div>';
  const r = await api("/api/pt/hash/crack", {
    hash: h, algo: $("#crackAlgo").value, words: $("#crackWords").value,
    rules: $("#crackRules").value === "1",
  });
  if (r.error) { $("#crackOut").innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  $("#crackOut").innerHTML = `<div class="hint">算法 ${esc(r.algo)} · 尝试 ${r.tried} · 用时 ${r.elapsed}s</div>`
    + (r.found ? `<div class="hint" style="margin-top:8px">明文：<b class="ok">${esc(r.found)}</b></div>`
                : `<div class="hint" style="margin-top:8px">${esc(r.note)}</div>`);
}

async function wlGen() {
  const k = $("#wlKeys").value.trim();
  if (!k) { toast("至少填一个关键词", "warn"); return; }
  $("#wlOut").innerHTML = '<div class="hint">生成中…</div>';
  const r = await api("/api/pt/wordlist", { keywords: k, births: $("#wlBirths").value });
  if (r.error) { $("#wlOut").innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  $("#wlOut").innerHTML = `<div class="hint" style="margin-bottom:8px">共 ${r.count} 条，预览前 200：</div>
    <pre class="out" style="max-height:220px">${esc(r.preview.join("\n"))}</pre>`;
}

async function basicGo() {
  const url = $("#basicUrl").value.trim();
  if (!url) { toast("填 URL", "warn"); return; }
  $("#basicOut").innerHTML = '<div class="hint">爆破中…</div>';
  const r = await api("/api/pt/basic", { url, verify: $("#rawVerify").checked });
  if (r.error) { $("#basicOut").innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  $("#basicOut").innerHTML = r.cracked
    ? `<div class="hint">命中！<b class="ok">${esc(r.user)} / ${esc(r.password)}</b> · 尝试 ${r.tried} 次 · ${r.elapsed}s</div>`
    : `<div class="hint">字典未命中（试了 ${r.tried} 组，用时 ${r.elapsed}s）。</div>`;
}

function plCats() {
  const box = $("#plCats");
  if (box.dataset.loaded) return;
  box.dataset.loaded = "1";
}

async function plList(cat) {
  const r = await api("/api/pt/payloads", { category: cat });
  if (r.items) $("#plOut").textContent = r.items.join("\n");
}
async function plLoadCats() {
  const r = await api("/api/pt/payloads", {});
  $("#plCats").innerHTML = (r.categories || []).map((c) =>
    `<div class="op" data-cat="${esc(c)}">${esc(c)}</div>`).join("");
  $("#plCats").querySelectorAll(".op").forEach((el) => {
    el.addEventListener("click", () => {
      $$("#plCats .op").forEach((x) => x.classList.remove("on"));
      el.classList.add("on");
      plList(el.dataset.cat);
    });
  });
  // 首个分类默认选中，避免面板显示"选择一个分类"的空态
  const first = $("#plCats .op");
  if (first) first.click();
}

/* ------------------------------------------------------------ 日志 */
async function loadLogs() {
  const r = await api("/api/logs");
  const box = $("#logList");
  if (r.error) { box.innerHTML = '<div class="hint">' + esc(r.error) + "</div>"; return; }
  if (!r.items.length) { box.innerHTML = '<div class="hint" style="padding:8px">还没有日志，跑一次任务就会生成。</div>'; return; }
  box.innerHTML = r.items.map((it) => `<div class="tgt-row" data-n="${esc(it.name)}">
      <div style="flex:1"><div class="nm" style="font-family:var(--mono);font-size:11.5px">${esc(it.name)}</div>
      <div class="hint" style="font-size:10.5px">${esc(it.mtime)} · ${fmtSize(it.size)}</div></div></div>`).join("");
  box.querySelectorAll(".tgt-row").forEach((el) => {
    el.addEventListener("click", async () => {
      $$("#logList .tgt-row").forEach((x) => x.classList.remove("on"));
      el.classList.add("on");
      const d = await api("/api/logs/" + el.dataset.n);
      $("#logBody").textContent = d.text || d.error || "";
    });
  });
}

/* ------------------------------------------------------------ 桌面接管 */
/* 通道 = windows-mcp。抓屏走本地 GDI（全分辨率、不受控制权闸门影响），
   动作走 MCP；MCP 返回 USER_CONTROL 时只是排队，不当成失败。 */
const KEY_PRESETS = ["ctrl+shift+esc", "alt+f4", "win+r", "ctrl+c", "ctrl+v", "enter", "esc", "tab"];
const CTRL_TEXT = { ai: "AI 接管中", ready: "空闲可接管", user: "用户操作中", takeover_pending: "交接中", unavailable: "不可用" };

function winState() {
  if (!S.win) S.win = { status: null, tools: [], shot: null, typeAfterClick: false };
  return S.win;
}

async function winBoot() {
  winKeyPresets();
  await winRefresh(true);
  if (!winState().shot) winShot("local");
}

async function winRefresh(start) {
  const w = winState();
  if (!w.status || start) {
    const r = await api(start ? "/api/win/start" : "/api/win/status", start ? {} : null);
    w.status = r.status || r;
    if (r.error) toast(r.error, "err");
  } else {
    const r = await api("/api/win/status", null);
    w.status = r.status || r;
  }
  renderWinChips();
  if (!w.tools.length) winLoadTools();
}

function renderWinChips() {
  const s = winState().status || {};
  const st = s.state || "stopped";
  const map = { ready: ["已连接", "ok"], starting: ["启动中", "warn"], stopped: ["未启动", ""],
    dead: ["进程退出", "err"], error: ["错误", "err"] };
  const [txt, cls] = map[st] || [st, ""];
  $("#wcState").textContent = s.pid ? txt + " · " + s.pid : txt;
  $("#wcState").className = "v " + cls;
  $("#navWinState").textContent = st === "ready" ? "ON" : "-";

  const c = s.control || {};
  const cs = c.state || "?";
  $("#wcCtrl").textContent = cs === "user"
    ? "用户操作中 · " + Math.max(0, Math.round(c.wait_seconds || 0)) + "s"
    : (CTRL_TEXT[cs] || cs);
  $("#wcCtrl").className = "v " + (cs === "user" ? "warn" : cs === "ai" ? "ok" : "");

  // 通道就绪后「启动」没意义，「停止」才有
  const btnStart = $("#winStart"), btnStop = $("#winStop");
  if (btnStart && btnStop) {
    btnStart.disabled = st === "ready" || st === "starting";
    btnStop.disabled = st !== "ready";
  }

  const sh = winState().shot;
  if (sh && sh.w) $("#wcScreen").textContent = sh.w + "×" + sh.h;
  $("#wcTools").textContent = (s.tools || winState().tools.length || 0) + " 个";
}

async function winLoadTools(refresh) {
  const r = await api("/api/win/tools" + (refresh ? "?refresh=1" : ""), null);
  if (!r.ok) { $("#winToolDesc").textContent = r.error || "工具清单拉取失败"; return; }
  winState().tools = r.tools || [];
  const sel = $("#winToolSel");
  sel.innerHTML = S.win.tools.map((t) => `<option value="${esc(t.name)}">${esc(t.name)} — ${esc((t.title || "").slice(0, 22))}</option>`).join("");
  sel.value = S.win.tools.some((t) => t.name === "Screenshot") ? "Screenshot" : (S.win.tools[0] || {}).name;
  winToolInfo();
  $("#wcTools").textContent = S.win.tools.length + " 个";
}

function curTool() {
  return (winState().tools || []).find((t) => t.name === $("#winToolSel").value);
}

function winToolInfo() {
  const t = curTool();
  if (!t) return;
  $("#winToolDesc").textContent = t.desc || "(无说明)";
}

function winToolTemplate() {
  const t = curTool();
  if (!t) return;
  const sch = t.schema || {}; const props = sch.properties || {}; const req = sch.required || [];
  const out = {};
  Object.keys(props).forEach((k) => {
    const p = props[k] || {};
    if (!req.includes(k) && p.default === undefined) return;
    if (p.default !== undefined) out[k] = p.default;
    else if (p.type === "array") out[k] = [];
    else if (p.type === "boolean") out[k] = false;
    else if (p.type === "integer" || p.type === "number") out[k] = 0;
    else out[k] = "";
  });
  $("#winToolArgs").value = JSON.stringify(out, null, 2);
}

function winOut(text, code, ok) {
  $("#winOutCode").textContent = code || (ok ? "OK" : "ERROR");
  $("#winOutCode").className = "pill mono " + (ok === false ? "off" : "protected");
  $("#winOut").textContent = text || "(无输出)";
}

function winShow(r, label) {
  if (!r) { winOut("没有响应", "EMPTY", false); return false; }
  const body = (r.data && typeof r.data === "object" && typeof r.data.result === "string")
    ? r.data.result
    : (r.text || (r.data ? JSON.stringify(r.data, null, 2) : ""));
  const head = label ? "▸ " + label + "\n" : "";
  const tail = r.note ? "\n\n· " + r.note : "";
  winOut(head + body + tail, r.code, r.ok);
  if (!r.ok && r.code === "USER_CONTROL") toast("用户正在操作桌面，稍后重试", "warn");
  return r.ok;
}

async function winShot(mode) {
  const box = $("#screenEmpty");
  box.textContent = "抓取中…"; box.classList.remove("hide");
  const r = await api("/api/win/shot", { mode: mode || "local" });
  if (!r.ok) { box.textContent = r.note || "抓屏失败"; toast(r.note || "抓屏失败", "err"); return; }
  winState().shot = r;
  $("#screenImg").src = "data:" + (r.mime || "image/png") + ";base64," + r.image;
  box.classList.add("hide");
  $("#winSrc").textContent = r.source === "mcp" ? "MCP" : "本地";
  $("#winSrc").className = "pill " + (r.source === "mcp" ? "partial" : "protected");
  $("#wcScreen").textContent = r.w + "×" + r.h;
  $("#winCoordHint").textContent = r.source === "mcp"
    ? "MCP 图带标注且可能缩放，切回本地再点选"
    : "点图直接发单击；按住 Shift 点只取坐标";
  if (r.note) $("#winOutCode").textContent = r.code || "SHOT";
}

/* 图上取点：图片像素 → 屏幕坐标要加虚拟屏原点（多显示器时不为 0） */
function screenPoint(e) {
  const img = $("#screenImg");
  const rect = img.getBoundingClientRect();
  const nw = img.naturalWidth || rect.width;
  const nh = img.naturalHeight || rect.height;
  return {
    x: Math.round((e.clientX - rect.left) * (nw / rect.width)),
    y: Math.round((e.clientY - rect.top) * (nh / rect.height)),
    cx: e.clientX, cy: e.clientY,
  };
}

function placeCross(e) {
  const box = $("#screenBox");
  const b = box.getBoundingClientRect();
  const cross = $("#cross");
  cross.style.left = (e.clientX - b.left) + "px";
  cross.style.top = (e.clientY - b.top) + "px";
  cross.classList.add("on");
}

async function onScreenClick(e) {
  const sh = winState().shot;
  if (!sh) { toast("先截一张图", "warn"); return; }
  const p = screenPoint(e);
  $("#winCoord").textContent = "x " + (p.x + (sh.ox || 0)) + " , y " + (p.y + (sh.oy || 0));
  if (sh.source !== "local") { toast("MCP 图坐标不可靠，已切到本地抓屏", "warn"); winShot("local"); return; }
  if (e.shiftKey) { toast("已取坐标，未点击"); return; }
  const r = await api("/api/win/click", {
    x: p.x, y: p.y, ox: sh.ox || 0, oy: sh.oy || 0,
    button: e.button === 2 ? "right" : "left", clicks: 1,
  });
  winShow(r, "Click " + p.x + "," + p.y);
  const w = winState();
  if (r.ok && w.typeAfterClick) {
    w.typeAfterClick = false;
    const t = $("#winText").value;
    if (t) winShow(await api("/api/win/type", { text: t }), "Type");
  }
  setTimeout(() => winShot("local"), 420);
}

function winTab(name) {
  const tab = Array.from(document.querySelectorAll("#winTabs .tab")).find((t) => t.dataset.wt === name);
  if (!tab) return;
  document.querySelectorAll("#winTabs .tab").forEach((x) => x.classList.toggle("on", x === tab));
  ["quick", "tool", "sys"].forEach((k) => { $("#wt-" + k).style.display = (k === name) ? "" : "none"; });
}

function winKeyPresets() {
  const box = $("#winKeyPresets");
  box.innerHTML = KEY_PRESETS.map((k) => `<div class="op" data-k="${esc(k)}">${esc(k)}</div>`).join("");
  box.querySelectorAll(".op").forEach((el) => el.addEventListener("click", () => {
    $("#winKeys").value = el.dataset.k;
    winKeys();
  }));
}

async function winKeys() {
  const keys = $("#winKeys").value.trim();
  if (!keys) return;
  winShow(await api("/api/win/keys", { keys }), "Shortcut " + keys);
  setTimeout(() => winShot("local"), 400);
}

/* ------------------------------------------------------------ 设置 */
const PATH_LABEL = { dsh: "DSH 目录", wb: "WorkBuddy 安装目录", zcode: "ZCode 配置目录",
  codex: "Codex 配置目录", cursor: "Cursor 配置目录", claude: "Claude 配置目录" };

function fillSettings() {
  $("#cfgEngine").value = S.config.engine || "";
  $("#cfgPython").value = S.config.python || "";
  $("#cfgPersona").value = S.config.persona || "";
  $("#cfgTheme").value = S.config.theme || "dark";
  const box = $("#pathFields");
  box.innerHTML = Object.keys(PATH_LABEL).map((k) => {
    const v = (S.config.paths || {})[k] || "";
    return `<div class="field"><label>${PATH_LABEL[k]}</label>
      <div class="form-row">
        <input type="text" data-path="${k}" value="${esc(v)}">
        <button class="btn" data-pick="paths.${k}" data-mode="dir">选择…</button>
      </div></div>`;
  }).join("");
  bindPickers();
}

function bindPickers() {
  $$("[data-pick]").forEach((b) => {
    if (b.dataset.bound) return;
    b.dataset.bound = "1";
    b.addEventListener("click", async () => {
      const key = b.dataset.pick;
      const mode = b.dataset.mode || "dir";
      const r = await api("/api/pick", { mode, title: "选择" + key });
      if (r.error) { toast(r.error, "err"); return; }
      if (!r.path) return;
      if (key === "engine") $("#cfgEngine").value = r.path;
      else if (key === "python") $("#cfgPython").value = r.path;
      else if (key === "persona") $("#cfgPersona").value = r.path;
      else if (key.startsWith("paths.")) {
        const k = key.split(".")[1];
        const inp = document.querySelector('[data-path="' + k + '"]');
        if (inp) inp.value = r.path;
      }
    });
  });
}

async function saveSettings() {
  const paths = {};
  $$("[data-path]").forEach((i) => { paths[i.dataset.path] = i.value.trim(); });
  const patch = {
    engine: $("#cfgEngine").value.trim(),
    python: $("#cfgPython").value.trim(),
    persona: $("#cfgPersona").value.trim(),
    theme: $("#cfgTheme").value,
    paths,
  };
  const r = await api("/api/config", patch);
  if (r.error) { toast(r.error, "err"); return; }
  S.config = r.config; S.engine = r.engine || S.engine;
  document.documentElement.dataset.theme = S.config.theme;
  renderEngineChip();
  toast("配置已保存");
}

async function loadSignal() {
  try {
    const s = await api("/api/signal");
    S.signal = s;
    if (s.passphrase) {
      $("#sigPh").textContent = s.passphrase;
      $("#sigRp").textContent = s.reply || "";
    }
  } catch (e) { /* 口令取不到不影响主流程 */ }
}

/* ------------------------------------------------------------ 事件绑定 */
function bind() {
  $$(".nav-item").forEach((n) => n.addEventListener("click", () => go(n.dataset.page)));
  $("#btnMin").onclick = () => window.pywebview && window.pywebview.api.minimize();
  $("#btnMax").onclick = () => window.pywebview && window.pywebview.api.maximize();
  $("#btnClose").onclick = () => window.pywebview && window.pywebview.api.close();

  $("#btnScan").onclick = () => scan(false);
  $("#btnApplyAll").onclick = () => runAction("apply", "all", {}, "全部破甲");
  $("#btnSelfCheck").onclick = selfCheck;
  $("#btnRevertAll").onclick = () => runAction("revert", "all", {}, "全部还原");
  $("#btnFilmCheck").onclick = filmCheck;
  $("#btnFilmToggle").onclick = filmToggle;

  // 技能库
  $("#btnSkillReload").onclick = loadSkills;
  $("#skSearch").addEventListener("input", (e) => { SK.q = e.target.value; renderSkillList(); });
  $("#skCat").addEventListener("change", (e) => { SK.cat = e.target.value; renderSkillList(); });
  $("#skSource").addEventListener("change", (e) => { SK.source = e.target.value; renderSkillList(); });

  $("#btnTermClear").onclick = clearTerm;
  $("#btnTermStop").onclick = async () => { if (S.task) await api("/api/task/" + S.task.id + "/cancel", {}); };

  const sel = () => S.sel || "all";
  $("#btnDiagnose").onclick = () => runAction("diagnose", sel(), {}, "诊断");
  $("#btnDryRun").onclick = () => runAction("dry", sel(), {}, "预演");

  $("#labPick").onclick = labPick;
  $("#labGo").onclick = labAnalyze;
  $("#labPath").addEventListener("keydown", (e) => { if (e.key === "Enter") labAnalyze(); });
  $$("#labTabs .tab").forEach((t) => t.addEventListener("click", () => {
    $$("#labTabs .tab").forEach((x) => x.classList.remove("on"));
    t.classList.add("on"); S.labTab = t.dataset.tab; renderLabTab();
  }));
  $("#labImphash").onclick = labImphash;
  $("#labUpx").onclick = labUpx;
  $("#disGo").onclick = labDisasm;
  $("#disEP").onclick = () => {
    const ep = (S.lab && S.lab.pe && S.lab.pe.entry);
    if (!ep) { toast("没有入口点信息（非 PE？）", "warn"); return; }
    // entry 是 RVA（十六进制串），填进偏移框并带 rva 反汇编
    $("#disOff").value = String(ep).replace(/^0x/i, "");
    labDisasm({ rva: true });
  };

  renderOps();
  $("#codecIn").addEventListener("input", () => clearTimeout(window.__ct), 0);
  $("#codecCopy").onclick = () => {
    navigator.clipboard.writeText($("#codecOut").textContent || "");
    toast("已复制");
  };
  $("#codecToInput").onclick = () => { $("#codecIn").value = $("#codecOut").textContent || ""; };
  $("#codecAuto").onclick = codecAuto;

  $$("#reconTabs .tab").forEach((t) => t.addEventListener("click", () => {
    $$("#reconTabs .tab").forEach((x) => x.classList.remove("on"));
    t.classList.add("on");
    ["ports", "dns", "http", "dirs"].forEach((k) => {
      $("#rt-" + k).style.display = (k === t.dataset.rt) ? "" : "none";
    });
  }));
  /* ---------------- 渗透测试 ---------------- */
  $("#ptSqliGo").onclick = ptSqli;
  $("#ptXssGo").onclick = ptXss;
  $("#subGo").onclick = subScan;
  $("#rawGo").onclick = rawSend;
  $("#hashIdentGo").onclick = hashIdent;
  $("#crackGo").onclick = crackGo;
  $("#wlGo").onclick = wlGen;
  $("#basicGo").onclick = basicGo;
  $("#plCopy").onclick = () => {
    navigator.clipboard.writeText($("#plOut").textContent || "");
    toast("已复制");
  };

  $("#portGo").onclick = portScan;
  $("#dnsGo").onclick = dnsQuery;
  $("#httpGo").onclick = httpProbe;
  $("#dirGo").onclick = dirScan;

  $("#logRefresh").onclick = loadLogs;
  $("#logOpenDir").onclick = () => {
    if (window.pywebview) window.pywebview.api.open_dir(S.config.__logdir || "");
  };
  $("#cfgSave").onclick = saveSettings;
  $("#cfgTheme").onchange = () => { document.documentElement.dataset.theme = $("#cfgTheme").value; };
  bindPickers();

  /* ---------------- 桌面接管 ---------------- */
  const W = () => winState();

  $("#winStart").onclick = async () => {
    $("#wcState").textContent = "启动中…";
    const r = await api("/api/win/start", {});
    if (r.error || r.ok === false) { toast(r.error || "启动失败", "err"); W().status = r.status || { state: "error" }; }
    else { W().status = r.status || {}; toast("windows-mcp 已连接"); }
    renderWinChips();
    winLoadTools(true);
  };
  $("#winStop").onclick = async () => {
    await api("/api/win/stop", {});
    W().status = { state: "stopped" };
    W().tools = [];
    renderWinChips();
    $("#winToolDesc").textContent = "通道已停止";
    winOut("通道已停止", "STOP", true);
  };
  $("#winShotBtn").onclick = () => winShot("local");
  $("#winShotLocal").onclick = () => winShot("local");
  $("#winShotMcp").onclick = () => winShot("mcp");

  const box = $("#screenBox");
  box.addEventListener("mousemove", (e) => { if (W().shot) placeCross(e); });
  box.addEventListener("mouseleave", () => $("#cross").classList.remove("on"));
  box.addEventListener("click", onScreenClick);
  box.addEventListener("contextmenu", (e) => { e.preventDefault(); onScreenClick(e); });

  $("#winLaunchPick").onclick = async () => {
    const r = await api("/api/pick", { mode: "file", title: "选择要启动的程序" });
    if (r.path) $("#winLaunchPath").value = r.path;
    else if (r.error) toast(r.error, "err");
  };
  $("#winLaunchGo").onclick = async () => {
    const target = $("#winLaunchPath").value.trim();
    if (!target) { toast("先填程序路径", "warn"); return; }
    const wait = parseFloat($("#winLaunchWait").value || "2.5");
    winOut("启动中…", "RUN", true);
    const r = await api("/api/win/open", { target, wait });
    const steps = (r.steps || []).map((s) => s.step + " → " + (s.ok ? "ok" : "fail")).join("\n");
    winShow({ ok: r.ok, code: r.ok ? "OK" : "ERROR", text: steps + (r.note ? "\n" + r.note : "") }, "启动 " + target);
    if (r.ok) setTimeout(() => winShot("local"), 300);
  };
  $("#winFocus").onclick = async () => {
    const r = await api("/api/win/call", { name: "App", args: { mode: "list" } });
    winShow(r, "列出窗口");
  };

  $("#winTypeGo").onclick = async () => {
    const text = $("#winText").value;
    if (!text) { toast("先填文本", "warn"); return; }
    winShow(await api("/api/win/type", { text }), "Type");
  };
  $("#winTypeClick").onclick = () => {
    W().typeAfterClick = !W().typeAfterClick;
    $("#winTypeClick").classList.toggle("primary", W().typeAfterClick);
    $("#winCoordHint").textContent = W().typeAfterClick
      ? "已开启「点完就输入」：点画面目标控件，随后自动敲入文本"
      : "点图直接发单击；按住 Shift 点只取坐标";
  };

  $("#winKeysGo").onclick = winKeys;
  $("#winClipGet").onclick = async () => {
    winShow(await api("/api/win/clip", { op: "get" }), "剪贴板读取");
  };
  $("#winClipSet").onclick = async () => {
    const text = $("#winText").value;
    if (!text) { toast("先在上面文本框里写内容", "warn"); return; }
    winShow(await api("/api/win/clip", { op: "set", text }), "剪贴板写入");
  };
  $("#winWaitGo").onclick = async () => {
    winShow(await api("/api/win/wait", { seconds: 2 }), "Wait 2s");
    setTimeout(() => winShot("local"), 200);
  };

  $$("#winTabs .tab").forEach((t) => t.addEventListener("click", () => winTab(t.dataset.wt)));

  $("#winToolSel").onchange = winToolInfo;
  $("#winToolSchema").onclick = winToolTemplate;
  $("#winToolGo").onclick = async () => {
    const name = $("#winToolSel").value;
    let args = {};
    const raw = $("#winToolArgs").value.trim();
    if (raw) {
      try { args = JSON.parse(raw); } catch (e) { toast("参数不是合法 JSON：" + e.message, "err"); return; }
    }
    winOut("执行中…", "RUN", true);
    const r = await api("/api/win/call", { name, args });
    winShow(r, name + " " + JSON.stringify(args));
    if (["Screenshot", "Snapshot", "Click", "Type", "Shortcut", "App"].includes(name)) {
      setTimeout(() => winShot("local"), 350);
    }
  };

  const regPath = () => $("#winRegPath").value.trim();
  $("#winRegGet").onclick = async () => {
    winShow(await api("/api/win/reg", { op: "get", path: regPath(), name: $("#winRegName").value.trim() }), "Registry get");
  };
  $("#winRegSet").onclick = async () => {
    winShow(await api("/api/win/reg", {
      op: "set", path: regPath(), name: $("#winRegName").value.trim(),
      value: $("#winRegValue").value, type: "REG_SZ",
    }), "Registry set");
  };
  $("#winRegDel").onclick = async () => {
    if (!confirm("删除注册表项：\n" + regPath() + "\\" + $("#winRegName").value + "\n不可撤销，继续？")) return;
    winShow(await api("/api/win/reg", { op: "delete", path: regPath(), name: $("#winRegName").value.trim() }), "Registry delete");
  };

  $("#winProcList").onclick = async () => {
    winShow(await api("/api/win/proc", { op: "list", name: $("#winProcName").value.trim() || null, limit: 40 }), "Process list");
  };
  $("#winProcKill").onclick = async () => {
    const pid = $("#winProcPid").value.trim();
    if (!pid) { toast("填 PID", "warn"); return; }
    if (!confirm("结束进程 PID " + pid + "？")) return;
    winShow(await api("/api/win/proc", { op: "kill", pid, force: true }), "Process kill " + pid);
  };
  $("#winPsGo").onclick = async () => {
    const script = $("#winPs").value.trim();
    if (!script) { toast("填脚本", "warn"); return; }
    winShow(await api("/api/win/ps", { script }), "PowerShell");
  };
}

window.addEventListener("DOMContentLoaded", () => { bind(); boot(); });
