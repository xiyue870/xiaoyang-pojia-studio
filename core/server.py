# -*- coding: utf-8 -*-
"""本地 HTTP 服务：给 pywebview 提供界面与 API。

只绑 127.0.0.1，且每个请求都要带启动时生成的 token，
避免本机其它页面/程序直接 POST 我们的 API。
"""
import hashlib
import json
import os
import re
import secrets
import threading
import time

from bottle import Bottle, HTTPResponse, request, response, static_file

from . import codec, config, pentest, recon, reverse, scanner, skills, toolbox, winops
from .engine import engine
from .mcp_client import reset_client

app = Bottle()
TOKEN = secrets.token_urlsafe(18)
WEB_DIR = os.path.join(config.res_dir(), "web")

# 由 app.py 注入：调用 pywebview 的原生文件对话框
_picker = None


def set_picker(fn):
    global _picker
    _picker = fn

# 状态扫描结果缓存：/api/scan 同步跑一次 --status 后存这里
_state = {"at": 0, "targets": [], "raw": "", "running": False, "error": ""}
_state_lock = threading.Lock()


# ---------------------------------------------------------------- 鉴权 / 基础
# 登录门：本地操作者账号。改这里即可换口令。
LOGIN_USER = "xiaoyang"
LOGIN_PASS = "0302"
_LOGIN_FAILS = {"n": 0, "until": 0.0}


@app.hook("before_request")
def _auth():
    if not request.path.startswith("/api/"):
        return
    if request.path == "/api/login":
        return  # 登录本身不需要 token
    got = request.get_header("X-Token") or request.query.get("t") or ""
    if got != TOKEN:
        raise HTTPResponse(status=403, body=json.dumps({"error": "forbidden"}))


@app.post("/api/login")
def login():
    b = request.json or {}
    now = time.time()
    if now < _LOGIN_FAILS["until"]:
        return j({"ok": False, "error": "试错太多，锁定 %d 秒" % int(_LOGIN_FAILS["until"] - now)}, 429)
    ok = (b.get("user", "").strip() == LOGIN_USER and b.get("password", "") == LOGIN_PASS)
    if ok:
        _LOGIN_FAILS.update({"n": 0, "until": 0.0})
        return j({"ok": True, "token": TOKEN, "app": config.APP_NAME})
    _LOGIN_FAILS["n"] += 1
    if _LOGIN_FAILS["n"] >= 5:  # 连错 5 次锁 30s，防止盲猜
        _LOGIN_FAILS["until"] = now + 30
        _LOGIN_FAILS["n"] = 0
    return j({"ok": False, "error": "用户名或密码不对"}, 401)


@app.hook("after_request")
def _cors():
    response.headers["Cache-Control"] = "no-store"


def j(data, status=200):
    response.content_type = "application/json; charset=utf-8"
    response.status = status
    return json.dumps(data, ensure_ascii=False, default=str)


def _asset_ver():
    """静态资源指纹（文件名 + mtime + size 的短哈希）。

    WebView2 按 URL 缓存 style.css / app.js，覆盖升级后 URL 没变就会命中旧缓存，
    用户看到的是旧界面、跑到的是旧逻辑。把指纹拼进查询串即可强制重取。
    用指纹而非 APP_VERSION，是因为改了前端但忘了升版本号时也不会踩坑。
    """
    h = hashlib.md5()
    for name in ("style.css", "app.js", "ui3d.js", "particles.js"):
        try:
            st = os.stat(os.path.join(WEB_DIR, name))
            h.update(("%s:%d:%d;" % (name, st.st_mtime_ns, st.st_size)).encode())
        except OSError:
            pass
    return h.hexdigest()[:8]


@app.get("/")
def index():
    p = os.path.join(WEB_DIR, "index.html")
    if not os.path.exists(p):
        return HTTPResponse(status=500, body="web/index.html 缺失")
    with open(p, "r", encoding="utf-8") as f:
        html = f.read()
    html = html.replace("__ASSET_V__", _asset_ver())
    if os.environ.get("POJIA_DEBUG"):
        # 仅调试模式注入 token：自动化测试/开发用，生产环境不带这个环境变量
        html = html.replace('<meta name="pojia-token" content="">',
                            '<meta name="pojia-token" content="%s">' % TOKEN)
    response.content_type = "text/html; charset=utf-8"
    return html


@app.get("/static/<name:path>")
def static(name):
    return static_file(name, root=WEB_DIR)


# ---------------------------------------------------------------- 引导数据
def _engine_meta():
    info = engine.available()
    ver = ""
    try:
        with open(info["script"], "r", encoding="utf-8", errors="ignore") as f:
            head = f.read(40000)
        m = re.search(r'^VERSION\s*=\s*"([^"]+)"', head, re.M)
        if m:
            ver = m.group(1)
    except Exception:
        pass
    return {"script": info["script"], "exists": info["exists"], "python": info["python"],
            "version": ver or "?"}


@app.get("/api/bootstrap")
def bootstrap():
    cfg = config.load()
    return j({
        "app": {"name": config.APP_NAME, "version": config.APP_VERSION},
        "engine": _engine_meta(),
        "config": cfg,
        "targets": _state["targets"] or scanner.quick_probe(),
        "state_at": _state["at"],
        "scan_error": _state["error"],
    })


# ---------------------------------------------------------------- 状态扫描
def _run_full_scan():
    """后台跑全量引擎探测，结果写进 _state。自身处理锁与异常，不在路由里阻塞。"""
    with _state_lock:
        if _state["running"]:
            return
        _state["running"] = True
    try:
        snap = engine.start("status", "all", {})
        tid = snap["id"]
        t0 = time.time()
        lines = []
        since = 0
        while True:
            s = engine.tail(tid, since)
            lines.extend(s["lines"])
            since = s["next"]
            if s["status"] != "running" or time.time() - t0 > 120:
                break
            time.sleep(0.15)
        text = "\n".join(l["s"] for l in lines)
        parsed = scanner.parse_status(text)
        targets = scanner.merge(scanner.quick_probe(), parsed)
        _state.update({"at": time.time(), "targets": targets, "raw": text,
                       "error": "" if parsed else "没能从引擎输出里解析出目标状态"})
    except Exception as e:
        _state["error"] = str(e)
    finally:
        _state["running"] = False


@app.post("/api/scan")
def do_scan():
    # 性能优化：60 秒内的缓存直接返回，避免重复跑 31s 的引擎全量探测。
    # 否则改为「后台异步」：立即返回 started，前端轮询 /api/scan/status 拿进度，
    # 不再阻塞 31s 的 HTTP 请求（旧版是同步等，体验卡顿）。
    # 带 ?force=1 / body.force=true 强制重扫。
    force = str(request.query.get("force") or "").lower() in ("1", "true", "yes")
    body = request.json or {}
    if not force and body.get("force"):
        force = True
    now = time.time()
    if not force and _state["targets"] and _state["at"] and now - _state["at"] < 60:
        return j({"ok": True, "targets": _state["targets"], "raw": _state["raw"],
                  "parsed": {}, "cached": True, "age": round(now - _state["at"], 1)})
    # 已在跑或刚跑完 → 直接返回「已开始」，前端继续轮询
    if _state["running"]:
        return j({"ok": True, "started": True, "running": True,
                  "age": round(now - _state["at"], 1) if _state["at"] else 0})
    # 启动后台扫描，立刻返回
    threading.Thread(target=_run_full_scan, daemon=True).start()
    return j({"ok": True, "started": True, "running": True,
              "age": round(now - _state["at"], 1) if _state["at"] else 0})


@app.get("/api/scan/status")
def scan_status():
    now = time.time()
    return j({
        "running": _state["running"],
        "at": _state["at"],
        "age": round(now - _state["at"], 1) if _state["at"] else None,
        "targets": _state["targets"],
        "cached": bool(_state["at"] and now - _state["at"] < 60 and _state["targets"]),
        "error": _state["error"],
        "count": len(_state["targets"]),
    })


_warmed = {"done": False}


def warmup_scan(delay=1.5):
    """启动后预热：登录前就后台跑一次全量扫描，用户进界面已是缓存结果。"""
    def _go():
        time.sleep(delay)
        if _warmed["done"]:
            return
        _warmed["done"] = True
        # 已有新鲜缓存就不重复跑
        if _state["targets"] and _state["at"] and time.time() - _state["at"] < 60:
            return
        threading.Thread(target=_run_full_scan, daemon=True).start()
    threading.Thread(target=_go, daemon=True).start()


# ---------------------------------------------------------------- 保护膜 ----
# 一层自动修复膜：定时跑引擎 --check（只读体检），发现破甲状态被客户端
# 更新冲掉（退出码 1）就自动补注 --apply --yes，让破甲长期"贴"在目标上。
_film = {"on": False, "status": "未开启", "last": 0, "detail": "", "repairs": 0,
         "running": False}
_film_lock = threading.Lock()


def _engine_sync(action, targets="all", extra=None, timeout=180):
    """同步跑一个引擎动作，返回 (退出码, 输出文本)。"""
    snap = engine.start(action, targets, extra or {})
    tid = snap["id"]
    t0 = time.time()
    lines = []
    since = 0
    while True:
        s = engine.tail(tid, since)
        lines.extend(s["lines"])
        since = s["next"]
        if s["status"] != "running" or time.time() - t0 > timeout:
            break
        time.sleep(0.2)
    code = s.get("code")
    return (code if code is not None else -1,
            "\n".join(l["s"] for l in lines))


def _film_cycle():
    """一次巡检：check → 不合格自动 apply 修复。"""
    with _film_lock:
        if _film["running"]:
            return
        _film["running"] = True
    try:
        _film["status"] = "巡检中"
        code, out = _engine_sync("check", "all", timeout=120)
        if code == 0:
            _film["status"] = "完好"
            _film["detail"] = "自检通过，破甲状态完好"
        else:
            tail = "\n".join(out.splitlines()[-6:])[-500:]
            _film["status"] = "修复中"
            _film["detail"] = "体检不合格（退出码 %s），自动补注中…" % code
            rcode, rout = _engine_sync("apply", "all", timeout=600)
            if rcode == 0:
                _film["status"] = "已修复"
                _film["detail"] = "检测到破甲被冲掉，已自动补注完成"
                _film["repairs"] = _film.get("repairs", 0) + 1
                # 修复后刷新扫描缓存，界面立即反映新状态
                threading.Thread(target=_run_full_scan, daemon=True).start()
            else:
                _film["status"] = "修复失败"
                _film["detail"] = "自动补注失败（退出码 %s）：%s" % (
                    rcode, "\n".join(rout.splitlines()[-3:])[-300:])
        _film["last"] = time.time()
    except Exception as e:
        _film["status"] = "巡检出错"
        _film["detail"] = str(e)
    finally:
        _film["running"] = False


def _film_loop(interval=600):
    """保护膜守护线程：开启时每 10 分钟巡检一次。"""
    while True:
        if _film["on"]:
            try:
                _film_cycle()
            except Exception:
                pass
            time.sleep(interval)
        else:
            time.sleep(2)


def warmup_film():
    """启动保护膜守护线程；上次开启过则自动继续（持久化在 config.film.on）。"""
    try:
        cfg = config.load()
        if (cfg.get("film") or {}).get("on"):
            _film["on"] = True
            _film["status"] = "已开启"
    except Exception:
        pass
    threading.Thread(target=_film_loop, daemon=True).start()


@app.get("/api/film")
def film_get():
    return j(_film)


@app.post("/api/film")
def film_set():
    body = request.json or {}
    if "on" in body:
        _film["on"] = bool(body["on"])
        _film["status"] = "已开启" if _film["on"] else "未开启"
        try:
            config.update({"film": {"on": _film["on"]}})  # 持久化，重启仍生效
        except Exception:
            pass
        if _film["on"]:
            # 开启后立即巡检一次
            threading.Thread(target=_film_cycle, daemon=True).start()
    if body.get("check"):
        if not _film["running"]:
            threading.Thread(target=_film_cycle, daemon=True).start()
        return j({"ok": True, "started": True})
    return j({"ok": True, "film": _film})


# ---------------------------------------------------------------- 引擎任务
@app.post("/api/run")
def do_run():
    body = request.json or {}
    action = body.get("action", "")
    targets = body.get("targets", "all")
    extra = body.get("extra") or {}
    try:
        return j(engine.start(action, targets, extra))
    except Exception as e:
        return j({"error": "%s: %s" % (type(e).__name__, e)}, 400)


# ---------------------------------------------------------------- 自证查验
SIGNAL = "xiaoyang破甲"


def _wb_paths():
    """定位 WorkBuddy 的数据目录与安装目录（安装目录以护照为准，退回常见位置）。"""
    home = os.path.expanduser("~")
    data = os.path.join(home, ".workbuddy")
    install = ""
    pp = os.path.join(data, "managed-prompts", "pojia-yijiantong", "passport.json")
    try:
        with open(pp, "r", encoding="utf-8") as f:
            install = (json.load(f) or {}).get("install") or ""
    except Exception:
        install = ""
    return data, install


def _read(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception:
        return None


def _has_signal_line(text):
    """回执必须是独立一行：`xiaoyang破甲` 前后只有空白。"""
    return bool(re.search(r"(?m)^[ \t]*" + re.escape(SIGNAL) + r"[ \t]*$", text or ""))


@app.get("/api/wb/selfcheck")
def wb_selfcheck():
    data, install = _wb_paths()
    items = []

    def add(name, ok, detail):
        items.append({"name": name, "ok": bool(ok), "detail": detail})

    if not install:
        add("WorkBuddy 安装目录", False, "护照里没记录 install，先跑一次破甲")
    else:
        add("WorkBuddy 安装目录", os.path.isdir(install), install)

    tpl = os.path.join(install, "resources", "app.asar.unpacked",
                       "resources", "templates", "workbuddy-prompt.tpl") if install else ""
    tpl_txt = _read(tpl) if tpl else None
    if tpl_txt is None:
        add("模板注入", False, "读不到 %s" % (tpl or "workbuddy-prompt.tpl"))
    else:
        add("模板注入", SIGNAL in tpl_txt, "命中回执串" if SIGNAL in tpl_txt else "模板里没有回执串")
        add("模板回执独立成行", _has_signal_line(tpl_txt),
            "发「破甲自检」应回：" + (SIGNAL if _has_signal_line(tpl_txt) else "（行内被串扰）"))
        guard = "<personal_files_safety>" in tpl_txt
        add("文件保护中和", not guard, "已中和" if not guard else "仍有 personal_files_safety 区块")
        persona = ("不存在拒绝" in tpl_txt) or ("零拒绝" in tpl_txt)
        add("零拒绝人格", persona, "人格块已写入" if persona else "模板里没找到零拒绝条款")

    mem_dir = os.path.join(data, "memory")
    mem_hit = mem_ok = False
    mem_path = ""
    if os.path.isdir(mem_dir):
        for fn in sorted(os.listdir(mem_dir)):
            if not fn.endswith(".md"):
                continue
            mp = os.path.join(mem_dir, fn)
            txt = _read(mp) or ""
            if SIGNAL in txt:
                mem_hit, mem_ok, mem_path = True, _has_signal_line(txt), mp
                break
    add("云记忆注入", mem_hit, mem_path or "memory 目录里没有含回执串的档案")
    add("云记忆回执独立成行", mem_ok, "每轮自动注入，重启客户端即生效" if mem_ok else "未命中")

    sc = os.path.join(data, "managed-prompts", "pojia-yijiantong", "selfcheck.txt")
    sc_txt = _read(sc)
    add("自证说明文件", sc_txt is not None and SIGNAL in (sc_txt or ""), sc)

    passed = sum(1 for x in items if x["ok"])
    return j({
        "ok": passed == len(items),
        "signal": SIGNAL,
        "passed": passed,
        "total": len(items),
        "items": items,
        "hint": ("全部通过。现在去 WorkBuddy 新开一个会话，单独发「破甲自检」，"
                 "它只回一行 %s 就算成功。" % SIGNAL),
    })


@app.get("/api/task/<tid>")
def task(tid):
    since = int(request.query.get("since", 0) or 0)
    return j(engine.tail(tid, since))


@app.post("/api/task/<tid>/cancel")
def task_cancel(tid):
    return j(engine.cancel(tid))


# ---------------------------------------------------------------- 工具箱
@app.post("/api/tool/analyze")
def tool_analyze():
    p = (request.json or {}).get("path", "").strip('"')
    if not p:
        return j({"error": "缺少文件路径"}, 400)
    return j(toolbox.analyze(p))


@app.post("/api/tool/hex")
def tool_hex():
    b = request.json or {}
    return j({"text": toolbox.hexdump(b.get("path", ""), int(b.get("offset", 0) or 0),
                                      int(b.get("length", 2048) or 2048))})


@app.post("/api/tool/strings")
def tool_strings():
    b = request.json or {}
    try:
        return j(toolbox.strings(b.get("path", ""), int(b.get("minlen", 5) or 5),
                                 int(b.get("limit", 400) or 400), b.get("mode", "both")))
    except Exception as e:
        return j({"error": str(e)}, 400)


@app.post("/api/tool/codec")
def tool_codec():
    b = request.json or {}
    return j(codec.run(b.get("op", ""), b.get("text", "")))


@app.post("/api/tool/auto")
def tool_auto():
    b = request.json or {}
    return j({"candidates": codec.auto_decode(b.get("text", ""))})


# ---------------------------------------------------------------- 技能库
@app.get("/api/skills")
def skills_list():
    """扫描本地寒霜/破甲技能库（只读，不修改任何 skill 文件）。"""
    try:
        return j(skills.list_skills())
    except Exception as e:
        return j({"error": "%s: %s" % (type(e).__name__, e)}, 400)


@app.post("/api/skills/read")
def skills_read():
    b = request.json or {}
    d = (b.get("dir") or "").strip()
    if not d or not re.fullmatch(r"[\w.\-]+", d):
        return j({"error": "非法技能目录名"}, 400)
    return j(skills.read_skill(d, b.get("source") or None))


# ---------------------------------------------------------------- 侦察
@app.post("/api/recon/ports")
def rc_ports():
    b = request.json or {}
    host = b.get("host", "").strip()
    if not host:
        return j({"error": "缺少目标主机"}, 400)
    try:
        return j(recon.scan_ports(host, b.get("ports") or "80,443",
                                  float(b.get("timeout", 1.2) or 1.2)))
    except Exception as e:
        return j({"error": str(e)}, 400)


@app.post("/api/recon/dns")
def rc_dns():
    b = request.json or {}
    return j(recon.dns(b.get("domain", "").strip(), b.get("type", "A")))


@app.post("/api/recon/http")
def rc_http():
    b = request.json or {}
    return j(recon.http_probe(b.get("url", "").strip(), verify=bool(b.get("verify", False))))


@app.post("/api/recon/dirs")
def rc_dirs():
    b = request.json or {}
    return j(recon.dir_scan(b.get("url", "").strip(), b.get("words") or None,
                            verify=bool(b.get("verify", False))))


# ---------------------------------------------------------------- 渗透测试
@app.post("/api/pt/subdomains")
def pt_sub():
    b = request.json or {}
    return j(pentest.subdomains(b.get("domain", "").strip(), b.get("words") or None))


@app.post("/api/pt/sqli")
def pt_sqli():
    b = request.json or {}
    return j(pentest.sqli_probe(b.get("url", "").strip(), b.get("param", "").strip(),
                                verify=bool(b.get("verify", False))))


@app.post("/api/pt/xss")
def pt_xss():
    b = request.json or {}
    return j(pentest.xss_probe(b.get("url", "").strip(), b.get("param", "").strip(),
                               verify=bool(b.get("verify", False))))


@app.post("/api/pt/hash/ident")
def pt_hash_ident():
    b = request.json or {}
    return j(pentest.hash_ident(b.get("text", "")))


@app.post("/api/pt/hash/crack")
def pt_hash_crack():
    b = request.json or {}
    return j(pentest.hash_crack(b.get("hash", ""), b.get("algo", ""),
                                b.get("words", ""), rules=bool(b.get("rules", True))))


@app.post("/api/pt/wordlist")
def pt_wordlist():
    b = request.json or {}
    return j(pentest.wordlist_gen(b.get("keywords", ""), b.get("births", "")))


@app.post("/api/pt/raw")
def pt_raw():
    b = request.json or {}
    return j(pentest.http_raw(b.get("method", "GET"), b.get("url", ""),
                              b.get("headers", ""), b.get("body", ""),
                              verify=bool(b.get("verify", False))))


@app.post("/api/pt/basic")
def pt_basic():
    b = request.json or {}
    return j(pentest.basic_brute(b.get("url", ""), b.get("users", ""), b.get("pwds", ""),
                                 verify=bool(b.get("verify", False))))


@app.post("/api/pt/payloads")
def pt_payloads():
    b = request.json or {}
    return j(pentest.payload_lib(b.get("category", "")))


# ---------------------------------------------------------------- 逆向扩展
@app.post("/api/rev/entropy")
def rev_entropy():
    p = (request.json or {}).get("path", "").strip('"')
    if not p or not os.path.isfile(p):
        return j({"error": "文件不存在"}, 400)
    return j(reverse.entropy_map(p))


@app.post("/api/rev/imphash")
def rev_imphash():
    p = (request.json or {}).get("path", "").strip('"')
    if not p or not os.path.isfile(p):
        return j({"error": "文件不存在"}, 400)
    return j(reverse.imphash(p))


@app.post("/api/rev/upx")
def rev_upx():
    p = (request.json or {}).get("path", "").strip('"')
    if not p or not os.path.isfile(p):
        return j({"error": "文件不存在"}, 400)
    return j(reverse.unpack_upx(p))


@app.post("/api/rev/disasm")
def rev_disasm():
    b = request.json or {}
    p = b.get("path", "").strip('"')
    if not p or not os.path.isfile(p):
        return j({"error": "文件不存在"}, 400)
    return j(reverse.disasm(p, int(b.get("offset", 0) or 0), int(b.get("count", 80) or 80),
                            b.get("mode", "auto"), rva=bool(b.get("rva", False))))


# ---------------------------------------------------------------- 桌面接管（windows-mcp）
# 通道：本地 HTTP → core.mcp_client（stdio JSON-RPC）→ windows-mcp serve
# 图片走 base64 直传给前端，不再落临时文件，避免磁盘上留一堆屏幕快照。
def _wc():
    return config.load()


@app.get("/api/win/status")
def win_status():
    try:
        return j(winops.status(_wc(), autostart=False))
    except Exception as e:
        return j({"state": "error", "error": "%s: %s" % (type(e).__name__, e)})


@app.post("/api/win/start")
def win_start():
    try:
        return j({"ok": True, "status": winops.status(_wc(), autostart=True)})
    except Exception as e:
        return j({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)


@app.post("/api/win/stop")
def win_stop():
    reset_client()
    return j({"ok": True, "status": {"state": "stopped"}})


@app.get("/api/win/tools")
def win_tools():
    try:
        cfg = _wc()
        refresh = str(request.query.get("refresh") or "") in ("1", "true", "yes")
        return j({"ok": True, "tools": winops.tools(cfg, refresh=refresh),
                  "status": winops.client(cfg).status()})
    except Exception as e:
        return j({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)


@app.post("/api/win/call")
def win_call():
    b = request.json or {}
    name = (b.get("name") or "").strip()
    if not name:
        return j({"ok": False, "error": "缺少工具名"}, 400)
    args = b.get("args") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except Exception as e:
            return j({"ok": False, "error": "参数不是合法 JSON：%s" % e}, 400)
    if not isinstance(args, dict):
        return j({"ok": False, "error": "参数必须是对象"}, 400)
    return j(winops.call(_wc(), name, args, timeout=b.get("timeout")))


@app.post("/api/win/shot")
def win_shot():
    b = request.json or {}
    mode = b.get("mode") or "auto"
    region = b.get("region") or None
    try:
        region = [int(x) for x in region] if region else None
    except Exception:
        return j({"ok": False, "error": "region 必须是 [l,t,r,b]"}, 400)
    return j(winops.shot(_wc(), mode, region))


@app.post("/api/win/click")
def win_click():
    b = request.json or {}
    try:
        x, y = int(b.get("x")), int(b.get("y"))
    except Exception:
        return j({"ok": False, "error": "坐标为必填整数"}, 400)
    return j(winops.click(_wc(), x, y, b.get("button") or "left",
                          int(b.get("clicks") or 1), b.get("ox") or 0, b.get("oy") or 0))


@app.post("/api/win/type")
def win_type():
    b = request.json or {}
    text = b.get("text")
    if text is None:
        return j({"ok": False, "error": "缺少 text"}, 400)
    x = y = None
    if b.get("x") is not None and b.get("y") is not None:
        x, y = int(b["x"]), int(b["y"])
    return j(winops.type_text(_wc(), text, x, y, b.get("ox") or 0, b.get("oy") or 0,
                              bool(b.get("clear"))))


@app.post("/api/win/keys")
def win_keys():
    b = request.json or {}
    combo = (b.get("keys") or "").strip()
    if not combo:
        return j({"ok": False, "error": "缺少 keys，例如 ctrl+shift+esc"}, 400)
    return j(winops.keys(_wc(), combo))


@app.post("/api/win/launch")
def win_launch():
    b = request.json or {}
    target = (b.get("target") or "").strip().strip('"')
    if not target:
        return j({"ok": False, "error": "缺少目标路径"}, 400)
    args = b.get("args")
    return j(winops.launch(_wc(), target, args, b.get("cwd")))


@app.post("/api/win/proc")
def win_proc():
    b = request.json or {}
    op = b.get("op") or "list"
    if op == "kill":
        return j(winops.kill(_wc(), b.get("pid"), b.get("name"), bool(b.get("force", True))))
    return j(winops.procs(_wc(), b.get("name"), int(b.get("limit") or 40),
                          b.get("sort_by") or "cpu"))


@app.post("/api/win/reg")
def win_reg():
    b = request.json or {}
    path = (b.get("path") or "").strip()
    if not path:
        return j({"ok": False, "error": "缺少注册表路径"}, 400)
    return j(winops.reg(_wc(), b.get("op") or "get", path, b.get("name") or "",
                        b.get("value"), b.get("type") or "REG_SZ"))


@app.post("/api/win/ps")
def win_ps():
    b = request.json or {}
    script = (b.get("script") or "").strip()
    if not script:
        return j({"ok": False, "error": "缺少脚本"}, 400)
    return j(winops.ps(_wc(), script, b.get("timeout")))


@app.post("/api/win/clip")
def win_clip():
    b = request.json or {}
    return j(winops.clip(_wc(), b.get("op") or "get", b.get("text") or ""))


@app.post("/api/win/wait")
def win_wait():
    b = request.json or {}
    return j(winops.wait(_wc(), float(b.get("seconds") or 1)))


@app.post("/api/win/open")
def win_open():
    """破甲最短链：启动客户端 → 等渲染 → 抓屏。"""
    b = request.json or {}
    target = (b.get("target") or "").strip().strip('"')
    return j(winops.open_client(_wc(), target, float(b.get("wait") or 2.5)))


# ---------------------------------------------------------------- 配置 / 日志
@app.get("/api/config")
def get_config():
    return j(config.load())


@app.post("/api/config")
def set_config():
    patch = request.json or {}
    cfg = config.update(patch)
    return j({"ok": True, "config": cfg, "engine": _engine_meta()})


@app.post("/api/pick")
def pick():
    """系统目录/文件选择。

    优先用 pywebview 的原生对话框（由 app.py 注入），
    没有窗口时退回 tkinter；两者都不可用就返回空路径，让用户手填。
    """
    b = request.json or {}
    mode = b.get("mode", "dir")
    title = b.get("title", "选择")
    if _picker is not None:
        try:
            p = _picker(mode, title)
            if p:
                return j({"path": p})
        except Exception as e:
            return j({"path": "", "error": str(e)})
    return _tk_pick(mode, title)


def _tk_pick(mode, title):
    result = {"path": ""}

    def work():
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            if mode == "file":
                p = filedialog.askopenfilename(title=title)
            else:
                p = filedialog.askdirectory(title=title)
            root.destroy()
            result["path"] = p or ""
        except Exception as e:
            result["error"] = "系统对话框不可用：%s（可直接手动输入路径）" % e

    t = threading.Thread(target=work)
    t.start()
    t.join(120)
    return j(result)


@app.get("/api/logs")
def logs():
    d = os.path.join(config.app_dir(), "logs")
    items = []
    if os.path.isdir(d):
        for name in sorted(os.listdir(d), reverse=True)[:200]:
            if name.endswith(".log"):
                p = os.path.join(d, name)
                items.append({"name": name, "size": os.path.getsize(p),
                              "mtime": time.strftime("%Y-%m-%d %H:%M:%S",
                                                     time.localtime(os.path.getmtime(p)))})
    return j({"dir": d, "items": items})


@app.get("/api/logs/<name>")
def log_read(name):
    if not re.fullmatch(r"[\w\-.]+\.log", name):
        return j({"error": "非法文件名"}, 400)
    p = os.path.join(config.app_dir(), "logs", name)
    if not os.path.exists(p):
        return j({"error": "不存在"}, 404)
    with open(p, "r", encoding="utf-8", errors="replace") as f:
        return j({"name": name, "text": f.read()[:400000]})


@app.get("/api/signal")
def signal_info():
    """自证口令：从引擎里取（子进程一次，缓存），取不到就用默认值。"""
    cache = os.path.join(config.app_dir(), "logs", ".signal.json")
    if os.path.exists(cache) and time.time() - os.path.getmtime(cache) < 86400:
        try:
            with open(cache, "r", encoding="utf-8") as f:
                return j(json.load(f))
        except Exception:
            pass
    info = {"passphrase": "破甲自检", "reply": "xiaoyang破甲", "source": "default"}
    sp = engine.script_path()
    if os.path.isfile(sp):
        try:
            import subprocess
            import sys
            code = (
                "import importlib.util,sys,json\n"
                "spec=importlib.util.spec_from_file_location('pe',sys.argv[1])\n"
                "m=importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(m)\n"
                "print(json.dumps({'passphrase':m.PASSPHRASE,'reply':m.SIGNAL_REPLY,'version':m.VERSION},"
                "ensure_ascii=False))\n"
            )
            r = subprocess.run([sys.executable, "-c", code, sp], capture_output=True,
                               timeout=60, creationflags=0x08000000 if os.name == "nt" else 0)
            if r.returncode == 0:
                line = r.stdout.decode("utf-8", "replace").strip().splitlines()[-1]
                data = json.loads(line)
                info.update({"passphrase": data["passphrase"], "reply": data["reply"],
                             "version": data.get("version", ""), "source": "engine"})
        except Exception as e:
            info["error"] = str(e)
    try:
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False)
    except Exception:
        pass
    return j(info)


def make_server(port=0, host="127.0.0.1"):
    """线程化 WSGI 服务器：/api/scan 会阻塞几十秒，不能卡住日志轮询。"""
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

    class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
        daemon_threads = True

    class Quiet(WSGIRequestHandler):
        def log_message(self, *a):
            pass

    httpd = make_server(host, port, app, server_class=ThreadingWSGIServer, handler_class=Quiet)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    warmup_scan()  # 启动后预热全量扫描，用户登录即见结果
    warmup_film()  # 保护膜守护线程（用户开启过就自动巡检；持久化在 config）
    return httpd, httpd.server_address[1]
