# -*- coding: utf-8 -*-
"""破甲引擎适配层。

不重写引擎逻辑：把现有 `破甲一键通.py` 当作子进程调用，逐行抓 stdout，
清洗 ANSI 颜色后按类型打标签，前端轮询增量拉取。
这样引擎升级（v8.x -> v9）时本界面零改动。
"""
import os
import re
import subprocess
import sys
import threading
import time
import uuid

from . import config

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# 引擎输出里的前缀标记 -> 前端着色用
KIND_RULES = [
    (re.compile(r"\[!\]|\[err|\[失败\]|出错|失败|错误"), "err"),
    (re.compile(r"\[warn|\[警告|\[warn \]|未破甲|未中和|不匹配|缺失"), "warn"),
    (re.compile(r"\[ok|\[ok  \]|已破甲|已注入|已就绪|成功"), "ok"),
    (re.compile(r"^\s*(──|╔|╚|║|─{3,})"), "sys"),
]


def _kind(text: str) -> str:
    for rx, k in KIND_RULES:
        if rx.search(text):
            return k
    return "out"


def _now() -> str:
    return time.strftime("%H:%M:%S")


class Task:
    """一次引擎调用的完整生命周期。前端只读 lines / status。"""

    __slots__ = ("id", "action", "targets", "lines", "status", "code",
                 "started", "ended", "logfile", "proc", "lock")

    def __init__(self, action: str, targets: str):
        self.id = uuid.uuid4().hex[:12]
        self.action = action
        self.targets = targets
        self.lines = []          # [{"i":n,"t":"12:00:01","s":"...","k":"ok"}]
        self.status = "running"  # running | done | failed | cancelled
        self.code = None
        self.started = time.time()
        self.ended = None
        self.logfile = ""
        self.proc = None
        self.lock = threading.Lock()

    def push(self, text: str, kind: str = "") -> None:
        with self.lock:
            self.lines.append({
                "i": len(self.lines),
                "t": _now(),
                "s": text,
                "k": kind or _kind(text),
            })

    def snapshot(self, since: int = 0, limit: int = 4000):
        with self.lock:
            chunk = self.lines[since:since + limit]
            return {
                "id": self.id,
                "action": self.action,
                "targets": self.targets,
                "status": self.status,
                "code": self.code,
                "total": len(self.lines),
                "next": since + len(chunk),
                "lines": chunk,
                "elapsed": round((self.ended or time.time()) - self.started, 1),
            }


class Engine:
    def __init__(self):
        self.tasks = {}
        self._last = None

    # ---- 路径 / 环境 -------------------------------------------------------
    def script_path(self) -> str:
        cfg = config.load()
        p = (cfg.get("engine") or "").strip()
        return p

    def python_exe(self) -> str:
        cfg = config.load()
        p = (cfg.get("python") or "").strip()
        if p and self._py_ok(p):
            return p
        # 打包后 sys.executable 是 exe 本身，不能直接当 python 跑脚本。
        # 优先级：随包嵌入式运行时 > 本机 PATH 真解释器 > 常见安装位。
        if getattr(sys, "frozen", False):
            rt = config.bundled_runtime()
            if rt:
                return rt
            import shutil
            for cand in (shutil.which("python"), shutil.which("py")):
                if cand and self._py_ok(cand):
                    return cand
            # 兜底：常见安装位置（用户级 + 系统级，不写死用户名）
            import glob
            local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
            pats = (os.path.join(local, r"Programs\Python\Python3*\python.exe"),
                    r"C:\Python3*\python.exe")
            for pat in pats:
                hits = sorted(glob.glob(pat), reverse=True)
                for h in hits:
                    if self._py_ok(h):
                        return h
            # 全都没找到：返回空串，让 available() 给出明确错误，
            # 而不是把 GUI exe 自己当 python 用（会开出第二个窗口或 9009）
            return ""
        return sys.executable

    _py_cache = {}

    def _py_ok(self, path) -> bool:
        """实跑验证解释器可用。

        关键修复（退出码 9009 的根因）：Windows 商店的占位 stub
        （%LOCALAPPDATA%\\Microsoft\\WindowsApps\\python3.exe）能被 which 找到，
        但一运行就打印「Python was not found」并以 9009 退出——
        所以不能只看文件存在，必须真跑一次 -c print(1) 确认返回 0。
        结果按路径缓存，避免每次启动都拉起子进程。
        """
        key = os.path.normcase(os.path.abspath(path))
        cached = self._py_cache.get(key)
        if cached is not None:
            return cached
        ok = False
        try:
            if os.path.isfile(path) and "windowsapps" not in key.lower():
                r = subprocess.run(
                    [path, "-c", "print(1)"], capture_output=True, timeout=20,
                    creationflags=0x08000000 if os.name == "nt" else 0)
                ok = (r.returncode == 0)
        except Exception:
            ok = False
        self._py_cache[key] = ok
        return ok

    def available(self):
        sp = self.script_path()
        ok = bool(sp) and os.path.isfile(sp)
        return {"ok": ok, "script": sp, "python": self.python_exe(),
                "exists": ok, "dir": os.path.dirname(sp) if sp else "",
                "python_ok": bool(self.python_exe())}

    # ---- 命令拼装 ----------------------------------------------------------
    _ARGV = {
        "status":   ["--status"],
        "diagnose": ["--diagnose"],
        "check":    ["--check"],
        "dry":      ["--dry-run", "--yes"],
        "apply":    ["--apply", "--yes"],
        "revert":   ["--revert", "--yes"],
        "snapshot": ["--snapshot"],
        "compare":  ["--compare"],
        "guard_status": ["--guard", "status"],
    }

    def build_argv(self, action: str, targets: str = "all", extra=None) -> list:
        extra = extra or {}
        if action.startswith("guard_"):
            tail = action.split("_", 1)[1]
            argv = ["--guard", tail]
        elif action in self._ARGV:
            argv = list(self._ARGV[action])
        else:
            raise ValueError("未知动作: %s" % action)

        if targets and targets != "none":
            argv += ["--target", targets]

        if extra.get("full") and action == "apply":
            argv.append("--full")
        if extra.get("force") and action == "apply":
            argv.append("--force")
        if extra.get("restart_wb") and action == "apply":
            argv.append("--restart-wb")
        if extra.get("purge_spill"):
            argv.append("--purge-spill")
        if extra.get("persona"):
            argv += ["--persona", str(extra["persona"])]

        # 手动路径：只在配置里有值时透传，避免覆盖引擎的自动探测
        cfg = config.load()
        pmap = {"dsh": "--dsh-dir", "wb": "--wb-install", "zcode": "--zcode-dir",
                "codex": "--codex-dir", "cursor": "--cursor-dir", "claude": "--claude-dir"}
        for k, flag in pmap.items():
            v = (cfg.get("paths") or {}).get(k, "")
            # WorkBuddy 新版是 versions/<版本>/ 布局，目录名还可能是中文；
            # 引擎按写死名字探测会落空（界面显示"未检测/0 处痕迹"）。
            # 配置没手动指定时，用界面侧的自动发现补一个 --wb-install。
            if not v and k == "wb":
                v = config.detect_wb_install()
            if v and os.path.exists(v):
                argv += [flag, v]
        return argv

    # ---- 执行 --------------------------------------------------------------
    def start(self, action: str, targets: str = "all", extra=None) -> dict:
        info = self.available()
        if not info["ok"]:
            t = Task(action, targets)
            t.push("[err] 引擎脚本不存在：%s" % (info["script"] or "(未配置)"), "err")
            t.push("[err] 到「设置」页把路径指向 破甲一键通.py 后重试。", "err")
            t.status, t.code, t.ended = "failed", -1, time.time()
            self.tasks[t.id] = t
            return t.snapshot()

        py = self.python_exe()
        if not py:
            t = Task(action, targets)
            t.push("[err] 本机没找到可用的 Python 解释器，且随包运行时缺失。", "err")
            t.push("[err] 请重新解压完整安装包（内含 runtime\\ 目录），或在「设置」页指定 python.exe。", "err")
            t.status, t.code, t.ended = "failed", -1, time.time()
            self.tasks[t.id] = t
            return t.snapshot()

        argv = [py, "-u", info["script"]] + self.build_argv(action, targets, extra)
        t = Task(action, targets)

        env = dict(os.environ)
        # 宿主（WorkBuddy/IDE）常注入 PYTHONHOME/PYTHONPATH，会把 embedded
        # runtime 的 stdlib 搜索路径带偏 -> `No module named encodings` 退出码 1。
        # 破甲引擎是独立子进程，必须清掉宿主的 Python 环境污染。
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONUTF8"] = "1"

        logdir = os.path.join(config.app_dir(), "logs")
        os.makedirs(logdir, exist_ok=True)
        t.logfile = os.path.join(logdir, "%s-%s.log" % (time.strftime("%Y%m%d-%H%M%S"), action))

        t.push("[sys] 引擎：%s" % os.path.basename(info["script"]), "sys")
        t.push("[sys] 命令：%s" % " ".join(argv[1:]), "sys")
        t.push("─" * 60, "sys")

        def worker():
            f = None
            try:
                f = open(t.logfile, "w", encoding="utf-8")
                f.write(" ".join(argv) + "\n\n")
                f.flush()
            except Exception:
                f = None

            creation = 0x08000000  # CREATE_NO_WINDOW：不弹黑框
            try:
                t.proc = subprocess.Popen(
                    argv,
                    cwd=os.path.dirname(info["script"]) or None,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    env=env,
                    creationflags=creation if os.name == "nt" else 0,
                )
            except Exception as e:
                t.push("[err] 启动失败：%s" % e, "err")
                t.status, t.code, t.ended = "failed", -1, time.time()
                if f:
                    f.close()
                return

            try:
                assert t.proc.stdout is not None
                for raw in iter(t.proc.stdout.readline, b""):
                    try:
                        line = raw.decode("utf-8", "replace")
                    except Exception:
                        line = str(raw)
                    line = ANSI_RE.sub("", line).rstrip("\r\n")
                    if not line.strip():
                        continue
                    t.push(line)
                    if f:
                        f.write(line + "\n")
                        f.flush()
                t.code = t.proc.wait()
            except Exception as e:
                t.push("[err] 读取输出中断：%s" % e, "err")
                t.code = -1
            finally:
                if f:
                    try:
                        f.write("\n[exit %s]\n" % t.code)
                        f.close()
                    except Exception:
                        pass
                if t.status != "cancelled":
                    t.status = "done" if t.code == 0 else "failed"
                t.ended = time.time()
                t.push("─" * 60, "sys")
                t.push("[sys] 结束，退出码 %s，耗时 %.1fs" % (t.code, (t.ended or 0) - t.started),
                       "ok" if t.code == 0 else "err")

        threading.Thread(target=worker, daemon=True).start()
        self.tasks[t.id] = t
        self._last = t.id
        # 只保留最近 30 个任务，防止长时间运行内存堆积
        if len(self.tasks) > 30:
            for k in list(self.tasks.keys())[:-30]:
                self.tasks.pop(k, None)
        return t.snapshot()

    def tail(self, task_id: str, since: int = 0) -> dict:
        t = self.tasks.get(task_id)
        if not t:
            return {"error": "no such task"}
        return t.snapshot(since)

    def cancel(self, task_id: str) -> dict:
        t = self.tasks.get(task_id)
        if not t:
            return {"error": "no such task"}
        if t.proc and t.proc.poll() is None:
            t.status = "cancelled"
            try:
                t.proc.terminate()
            except Exception:
                pass
            t.push("[warn] 用户中止", "warn")
        return {"ok": True}

    def last_task(self):
        return self._last


engine = Engine()
