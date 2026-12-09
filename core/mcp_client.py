# -*- coding: utf-8 -*-
"""MCP stdio 客户端（面向 windows-mcp）。

协议要点（2025-06-18 版 stdio 传输）：
  · 每条 JSON-RPC 消息一行，UTF-8 编码，`\\n` 结尾；没有 Content-Length 头。
  · 必须先 initialize，再发 notifications/initialized，之后才能 tools/list / tools/call。
  · 服务端会把 tool 结果拆成 content 数组：text / image 两种，结构化结果放在
    structuredContent 里（新版 SDK 才有，老版只给 text）。

这里只实现最小必要子集，不引第三方 MCP SDK —— 少一层依赖，打包体积和启动时间都可控。
"""
import collections
import json
import os
import shutil
import subprocess
import sys
import threading
import time


class MCPError(RuntimeError):
    """协议层或传输层错误。"""


class MCPTimeout(MCPError):
    """工具调用超时。windows-mcp 的 Snapshot 在 UI 树很大时会跑到十几秒。"""


def _default_uvx() -> str:
    """找 uvx：PATH 优先，其次用户级安装目录。"""
    p = shutil.which("uvx") or shutil.which("uvx.exe")
    if p:
        return p
    cand = os.path.join(os.path.expanduser("~"), ".local", "bin", "uvx.exe")
    return cand if os.path.exists(cand) else "uvx"


DEFAULT_ARGS = ["--python", "3.14", "windows-mcp", "serve"]


class MCPClient:
    """一次进程对应一个长连接；调用方拿单例（见模块底部 get_client）。"""

    def __init__(self, command=None, args=None, env=None, timeout=120):
        self.command = command or _default_uvx()
        self.args = list(args or DEFAULT_ARGS)
        self.extra_env = dict(env or {})
        self.timeout = float(timeout)

        self._proc = None
        self._lock = threading.RLock()          # 保护 _pending / 写管道
        self._write_lock = threading.Lock()     # 管道写入必须串行，否则两条消息会粘在一行
        self._pending = {}
        self._seq = 0
        self._reader = None
        self._err_reader = None
        self._stderr = collections.deque(maxlen=120)
        self._state = "stopped"
        self._last_error = ""
        self._server_info = {}
        self._tools_cache = None
        self._started_at = 0.0

    # ------------------------------------------------------------ 生命周期
    @property
    def state(self):
        if self._state == "ready" and (self._proc is None or self._proc.poll() is not None):
            self._state = "dead"
            self._last_error = "服务进程已退出（code=%s）" % (
                self._proc.returncode if self._proc else "?")
        return self._state

    def alive(self):
        return self.state == "ready"

    def start(self):
        with self._lock:
            if self.alive():
                return self.status()
            self.stop(_quiet=True)
            self._state = "starting"
            env = dict(os.environ)
            env.update(self.extra_env)
            env.setdefault("PYTHONIOENCODING", "utf-8")
            env.setdefault("PYTHONUTF8", "1")
            creation = 0
            if os.name == "nt":
                # 不弹控制台；uvx 首次解析依赖时会下载，别让黑框闪一下
                creation = 0x08000000
            try:
                self._proc = subprocess.Popen(
                    [self.command] + self.args,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    cwd=os.path.expanduser("~"),
                    env=env,
                    bufsize=0,
                    creationflags=creation,
                )
            except Exception as e:
                self._state = "error"
                self._last_error = "启动失败：%s" % e
                raise MCPError(self._last_error)
            self._reader = threading.Thread(target=self._read_loop, name="mcp-out", daemon=True)
            self._reader.start()
            self._err_reader = threading.Thread(target=self._err_loop, name="mcp-err", daemon=True)
            self._err_reader.start()

        try:
            res = self._rpc("initialize", {
                "protocolVersion": "2025-06-18",
                "capabilities": {"roots": {"listChanged": False}, "sampling": {}},
                "clientInfo": {"name": "pojia-studio", "version": "1.0.0"},
            }, timeout=90)
            self._server_info = res.get("serverInfo") or {}
            self._notify("notifications/initialized", {})
            self._state = "ready"
            self._started_at = time.time()
        except Exception as e:
            self._state = "error"
            self._last_error = "握手失败：%s" % e
            self.stop(_quiet=True)
            raise
        return self.status()

    def stop(self, _quiet=False):
        p, self._proc = self._proc, None
        self._state = "stopped"
        self._tools_cache = None
        with self._lock:
            for ev, _box in self._pending.values():
                ev.set()
            self._pending.clear()
        if not p:
            return True
        try:
            if p.poll() is None:
                try:
                    p.stdin.close()
                except Exception:
                    pass
                p.terminate()
                try:
                    p.wait(timeout=4)
                except Exception:
                    p.kill()
        except Exception as e:
            if not _quiet:
                self._last_error = "停止失败：%s" % e
        return True

    def status(self):
        st = self.state
        return {
            "state": st,
            "pid": (self._proc.pid if self._proc and st == "ready" else None),
            "server": self._server_info,
            "command": self.command,
            "args": self.args,
            "tools": len(self._tools_cache) if self._tools_cache else 0,
            "uptime": round(time.time() - self._started_at, 1) if self._started_at and st == "ready" else 0,
            "error": self._last_error,
            "stderr": list(self._stderr)[-8:],
        }

    # ------------------------------------------------------------ 传输
    def _err_loop(self):
        p = self._proc
        if not p or not p.stderr:
            return
        try:
            for raw in iter(p.stderr.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    self._stderr.append(line)
        except Exception:
            pass

    def _read_loop(self):
        p = self._proc
        if not p or not p.stdout:
            return
        try:
            for raw in iter(p.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                if not line.startswith("{"):
                    # 服务端偶尔往 stdout 打日志，别当协议消息
                    self._stderr.append(line)
                    continue
                try:
                    msg = json.loads(line)
                except Exception:
                    self._stderr.append("非 JSON 行：" + line[:200])
                    continue
                mid = msg.get("id")
                if mid is None:
                    continue
                with self._lock:
                    slot = self._pending.pop(mid, None)
                if slot:
                    slot[1]["msg"] = msg
                    slot[0].set()
        except Exception as e:
            self._stderr.append("读取线程异常：%s" % e)
        finally:
            # 进程死了要把所有等待者叫醒，否则调用方会卡到超时
            with self._lock:
                for ev, box in self._pending.values():
                    box["msg"] = {"error": {"message": "服务进程已关闭"}}
                    ev.set()
                self._pending.clear()

    def _send(self, payload):
        p = self._proc
        if not p or p.poll() is not None:
            raise MCPError("服务未运行")
        data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        with self._write_lock:
            p.stdin.write(data)
            p.stdin.flush()

    def _notify(self, method, params):
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def _rpc(self, method, params, timeout=None):
        timeout = float(timeout or self.timeout)
        with self._lock:
            self._seq += 1
            mid = self._seq
            ev = threading.Event()
            box = {}
            self._pending[mid] = (ev, box)
        try:
            self._send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}})
        except Exception as e:
            with self._lock:
                self._pending.pop(mid, None)
            raise MCPError(str(e))
        if not ev.wait(timeout):
            with self._lock:
                self._pending.pop(mid, None)
            raise MCPTimeout("%s 超时（%.0fs）" % (method, timeout))
        msg = box.get("msg") or {}
        if "error" in msg:
            err = msg["error"] or {}
            raise MCPError("%s 失败：%s" % (method, err.get("message") or err))
        return msg.get("result") or {}

    # ------------------------------------------------------------ 工具
    def tools(self, refresh=False):
        if self._tools_cache and not refresh:
            return self._tools_cache
        if not self.alive():
            self.start()
        res = self._rpc("tools/list", {})
        self._tools_cache = res.get("tools") or []
        return self._tools_cache

    def call(self, name, args=None, timeout=None):
        """调用工具，返回统一结构：

        {"ok": bool, "code": str, "text": str, "images": [{"mime","b64"}],
         "data": dict|None, "raw": dict, "elapsed": float}

        windows-mcp 在用户正在操作桌面时返回 {"code": "USER_CONTROL", "status": {...}}，
        这不是异常，是排队信号 —— 原样交给上层决定重试还是提示。
        """
        if not self.alive():
            self.start()
        t0 = time.time()
        res = self._rpc("tools/call", {"name": name, "arguments": args or {}},
                        timeout=timeout or self.timeout)
        out = self.parse_result(res)
        out["elapsed"] = round(time.time() - t0, 2)
        out["tool"] = name
        return out

    @staticmethod
    def parse_result(res):
        res = res or {}
        texts, images = [], []
        for item in res.get("content") or []:
            if not isinstance(item, dict):
                continue
            t = item.get("type")
            if t == "text":
                texts.append(item.get("text") or "")
            elif t == "image":
                images.append({"mime": item.get("mimeType") or "image/png",
                               "b64": item.get("data") or ""})
        data = res.get("structuredContent")
        text = "\n".join(x for x in texts if x)
        if isinstance(data, dict):
            code = data.get("code") or ("OK" if not res.get("isError") else "ERROR")
        else:
            data = None
            # 老版本只回 text，尽量把它当 JSON 解出来，方便上层拿字段
            code = "OK" if not res.get("isError") else "ERROR"
            if text.startswith("{") or text.startswith("["):
                try:
                    data = json.loads(text)
                    if isinstance(data, dict) and data.get("code"):
                        code = data["code"]
                except Exception:
                    data = None
        ok = code in ("OK", "SUCCESS", "DONE") and not res.get("isError")
        return {"ok": ok, "code": code, "text": text, "images": images,
                "data": data, "raw": res}


_client = None
_client_lock = threading.Lock()


def get_client(cfg=None):
    """按配置拿单例；配置改了（命令/参数）就重建。"""
    global _client
    wc = ((cfg or {}).get("windows_mcp") or {}) if isinstance(cfg, dict) else {}
    cmd = (wc.get("command") or "").strip() or None
    args = wc.get("args") or DEFAULT_ARGS
    timeout = wc.get("timeout") or 120
    with _client_lock:
        if _client and _client.command == (cmd or _default_uvx()) and _client.args == list(args):
            _client.timeout = float(timeout)
            return _client
        if _client:
            _client.stop(_quiet=True)
        _client = MCPClient(command=cmd, args=args, timeout=timeout)
        return _client


def reset_client():
    global _client
    with _client_lock:
        if _client:
            _client.stop(_quiet=True)
        _client = None
