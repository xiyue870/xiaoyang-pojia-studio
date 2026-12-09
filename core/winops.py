# -*- coding: utf-8 -*-
"""桌面操作层：把 windows-mcp 的 21 个工具收敛成破甲流程需要的那几个动作。

两条通道并存，各有用途：
  · shot()  本地 GDI 抓屏（PIL）—— 全分辨率、不受 windows-mcp 的"用户操作中"闸门影响，
            预览和坐标点选都走它，屏幕像素和图片像素一一对应。
  · 其余动作走 windows-mcp —— 真正注入键鼠、读写注册表、跑 PowerShell。
            windows-mcp 有控制权协调器：用户正在敲键盘/动鼠标时返回 USER_CONTROL，
            这是排队信号，本层统一翻译成 retry 提示，不吞掉。
"""
import base64
import io
import os
import socket
import time

from .mcp_client import MCPError, MCPTimeout, get_client


# ---------------------------------------------------------------- 基础
def client(cfg=None):
    return get_client(cfg)


def status(cfg=None, autostart=False):
    cli = client(cfg)
    if autostart and not cli.alive():
        try:
            cli.start()
        except Exception:
            pass
    st = cli.status()
    # 控制权：只读工具，不抢桌面，随时可调
    try:
        r = cli.call("ControlStatus", {}, timeout=8)
        st["control"] = r.get("data") or {"code": r.get("code")}
    except Exception as e:
        st["control"] = {"code": "UNAVAILABLE", "error": str(e)}
    return st


def tools(cfg=None, refresh=False):
    cli = client(cfg)
    out = []
    for t in cli.tools(refresh=refresh):
        out.append({
            "name": t.get("name"),
            "title": (t.get("annotations") or {}).get("title") or t.get("name"),
            "desc": (t.get("description") or "").split("\n")[0][:220],
            "schema": t.get("inputSchema") or {},
        })
    return out


def _norm(r, note=""):
    """统一响应：ok / code / text / data / wait / note。"""
    code = r.get("code") or ""
    out = {
        "ok": bool(r.get("ok")),
        "code": code,
        "text": (r.get("text") or "").strip()[:20000],
        "data": r.get("data"),
        "elapsed": r.get("elapsed"),
        "tool": r.get("tool"),
    }
    if note:
        out["note"] = note
    if code == "USER_CONTROL":
        st = (r.get("data") or {}).get("status") or {}
        out["wait"] = st.get("wait_seconds")
        out["note"] = "用户正在操作桌面，windows-mcp 暂不接管"
    elif code == "USER_TAKEOVER":
        out["note"] = "用户抢回控制权，动作已中断"
    elif code in ("UNAVAILABLE", "ERROR"):
        out["note"] = out.get("note") or "服务端返回错误"
    return out


def call(cfg, name, args=None, timeout=None):
    try:
        return _norm(client(cfg).call(name, args or {}, timeout=timeout))
    except MCPTimeout as e:
        return {"ok": False, "code": "TIMEOUT", "text": str(e), "note": "工具超时"}
    except MCPError as e:
        return {"ok": False, "code": "ERROR", "text": str(e)}
    except Exception as e:
        return {"ok": False, "code": "ERROR", "text": "%s: %s" % (type(e).__name__, e)}


# ---------------------------------------------------------------- 抓屏
def capture_local(region=None):
    """本地全屏抓图。返回 PNG base64 + 虚拟屏原点，坐标换算靠它。"""
    from PIL import ImageGrab
    import ctypes

    if os.name == "nt":
        u = ctypes.windll.user32
        ox, oy = u.GetSystemMetrics(76), u.GetSystemMetrics(77)   # SM_XVIRTUALSCREEN / Y
        vw, vh = u.GetSystemMetrics(78), u.GetSystemMetrics(79)
    else:
        ox = oy = 0
        vw = vh = 0

    im = ImageGrab.grab(all_screens=True) if region is None else ImageGrab.grab(bbox=tuple(region))
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return {
        "ok": True, "source": "local", "image": b64, "mime": "image/png",
        "w": im.size[0], "h": im.size[1],
        "ox": ox if region is None else int(region[0]),
        "oy": oy if region is None else int(region[1]),
        "vscreen": [vw, vh],
        "elapsed": 0,
    }


def shot(cfg=None, mode="auto", region=None):
    """mode: auto（先 MCP，被闸门挡了退回本地）/ local / mcp"""
    if mode in ("auto", "mcp"):
        args = {}
        if region:
            args["region"] = list(region)
        note = ""
        try:
            raw = client(cfg).call("Screenshot", args, timeout=45)
        except Exception as e:
            raw = {"ok": False, "code": "ERROR", "text": "%s: %s" % (type(e).__name__, e),
                   "images": [], "data": None}
        imgs = raw.get("images") or []
        if raw.get("ok") and imgs:
            return _image_payload(imgs[0], "mcp", raw.get("data"), raw.get("elapsed"), region)
        if raw.get("code") == "USER_CONTROL":
            st = ((raw.get("data") or {}).get("status") or {})
            note = "用户正在操作桌面（剩 %.0fs 空闲）" % (st.get("wait_seconds") or 0)
        elif raw.get("text"):
            note = raw["text"][:160]
        else:
            note = "MCP 截图不可用（%s）" % (raw.get("code") or "无返回")
        if mode == "mcp":
            return {"ok": False, "source": "mcp", "note": note}
    try:
        loc = capture_local(region)
        if mode == "auto":
            loc["note"] = (note + "；已改用本地抓屏") if note else "本地抓屏"
        return loc
    except Exception as e:
        return {"ok": False, "source": "local", "note": "抓屏失败：%s" % e}


def _image_payload(img, source, data, elapsed, region):
    """把 PNG 解一遍拿真实宽高：服务端可能缩放图，宽高只能信像素本身。"""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(base64.b64decode(img["b64"])))
        w, h = im.size
    except Exception:
        w = h = None
    return {"ok": True, "source": source, "image": img["b64"], "mime": img.get("mime"),
            "w": w, "h": h,
            "ox": int(region[0]) if region else 0, "oy": int(region[1]) if region else 0,
            "meta": data, "elapsed": elapsed,
            "note": "windows-mcp 截图（窗口元素带标注框，尺寸可能被缩放）"}


# ---------------------------------------------------------------- 输入
def click(cfg, x, y, button="left", clicks=1, ox=0, oy=0):
    """坐标传的是屏幕绝对坐标；预览图上算出来的点已经加过虚拟屏原点。"""
    return call(cfg, "Click",
                {"loc": [int(x) + int(ox), int(y) + int(oy)],
                 "button": button or "left", "clicks": int(clicks or 1)}, timeout=30)


def move(cfg, x, y, ox=0, oy=0, drag=False):
    return call(cfg, "Move", {"loc": [int(x) + int(ox), int(y) + int(oy)],
                              "drag": bool(drag)}, timeout=30)


def type_text(cfg, text, x=None, y=None, ox=0, oy=0, clear=False):
    args = {"text": text}
    if x is not None and y is not None:
        args["loc"] = [int(x) + int(ox), int(y) + int(oy)]
    if clear:
        args["clear"] = True
    return call(cfg, "Type", args, timeout=45)


def keys(cfg, combo):
    return call(cfg, "Shortcut", {"keys": combo}, timeout=30)


def scroll(cfg, x=None, y=None, direction="down", times=1, ox=0, oy=0):
    args = {"direction": direction, "wheel_times": int(times or 1)}
    if x is not None and y is not None:
        args["loc"] = [int(x) + int(ox), int(y) + int(oy)]
    return call(cfg, "Scroll", args, timeout=30)


def wait(cfg, seconds=1.0):
    return call(cfg, "Wait", {"duration": float(seconds)}, timeout=float(seconds) + 20)


# ---------------------------------------------------------------- 程序 / 进程
def launch(cfg, target, args=None, cwd=None):
    a = {"mode": "start", "target": target}
    if args:
        a["args"] = args if isinstance(args, list) else [args]
    if cwd:
        a["cwd"] = cwd
    return call(cfg, "App", a, timeout=60)


def app_windows(cfg):
    return call(cfg, "App", {"mode": "list"}, timeout=45)


def procs(cfg, name=None, limit=40, sort_by="cpu"):
    a = {"mode": "list", "limit": int(limit), "sort_by": sort_by}
    if name:
        a["name"] = name
    return call(cfg, "Process", a, timeout=45)


def kill(cfg, pid=None, name=None, force=True):
    a = {"mode": "kill", "force": bool(force)}
    if pid:
        a["pid"] = int(pid)
    if name:
        a["name"] = name
    return call(cfg, "Process", a, timeout=45)


# ---------------------------------------------------------------- 注册表 / Shell
def reg(cfg, op="get", path="", name="", value=None, reg_type="REG_SZ"):
    a = {"mode": op, "path": path}
    if name:
        a["name"] = name
    if op in ("set", "create"):
        a["value"] = value
        a["type"] = reg_type
    return call(cfg, "Registry", a, timeout=45)


def ps(cfg, script, timeout=None):
    return call(cfg, "PowerShell", {"command": script}, timeout=timeout or 120)


def clip(cfg, op="get", text=""):
    a = {"mode": op}
    if op in ("set", "paste", "copy"):
        a["text"] = text
    return call(cfg, "Clipboard", a, timeout=30)


def notify(cfg, title, message):
    return call(cfg, "Notification", {"title": title, "message": message}, timeout=30)


# ---------------------------------------------------------------- 常用组合
def open_client(cfg, exe, wait_s=2.5, shot_after=True):
    """启动一个客户端并等它出窗口，然后抓一张图。

    这是破甲流程最短的一条链：起进程 → 等渲染 → 抓屏 → 把窗口交给后续点击。
    """
    steps = []
    if not exe or not os.path.exists(exe):
        return {"ok": False, "note": "可执行文件不存在：%s" % exe, "steps": steps}
    r1 = launch(cfg, exe)
    steps.append({"step": "launch", **r1})
    if not r1.get("ok"):
        return {"ok": False, "note": r1.get("note") or r1.get("text"), "steps": steps}
    time.sleep(max(0.2, float(wait_s)))
    if shot_after:
        s = shot(cfg, "local")
        steps.append({"step": "shot", "ok": s.get("ok"), "w": s.get("w"), "h": s.get("h")})
    return {"ok": True, "steps": steps}


def probe_ports(host="127.0.0.1", ports=(135, 445, 3389), timeout=0.8):
    """顺手给桌面层加一个纯 socket 探活：不依赖 MCP，判断 445/3389 之类是否开着。"""
    out = []
    for p in ports:
        s = socket.socket()
        s.settimeout(timeout)
        t0 = time.time()
        try:
            s.connect((host, int(p)))
            out.append({"port": int(p), "open": True, "ms": int((time.time() - t0) * 1000)})
        except Exception as e:
            out.append({"port": int(p), "open": False, "err": type(e).__name__})
        finally:
            s.close()
    return out
