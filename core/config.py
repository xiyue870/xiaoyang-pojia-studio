# -*- coding: utf-8 -*-
"""配置读写：引擎路径、窗口状态、主题、常用开关。"""
import json
import os
import re
import sys

APP_NAME = "XiaoYang-PoJia"
APP_DISPLAY = "小洋破甲"
APP_VERSION = "2.4.0"


def app_dir() -> str:
    """程序所在目录（打包后是 exe 所在目录，源码态是本文件的上上级）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def res_dir() -> str:
    """资源目录（打包后是 _MEIPASS，源码态同 app_dir）。

    PyInstaller 6 把 contents 放在 _internal，_MEIPASS 指向它；个别版本/配置
    下 _MEIPASS 可能指到 exe 同级目录。这里做一次实在校验：哪个目录里真有
    web/index.html 就用哪个，避免打包后界面打不开。
    """
    if getattr(sys, "frozen", False):
        candidates = []
        mp = getattr(sys, "_MEIPASS", None)
        if mp:
            candidates.append(mp)
        candidates.append(os.path.dirname(sys.executable))   # exe 同级
        candidates.append(app_dir())
        for c in candidates:
            if c and os.path.isfile(os.path.join(c, "web", "index.html")):
                return c
        return candidates[0] if candidates else app_dir()
    return app_dir()


CONFIG_PATH = os.path.join(app_dir(), "config.json")

DEFAULTS = {
    # 破甲引擎：指向现有 pojia-next 的脚本；用户可在设置页改
    "engine": r"E:\破甲软件\pojia-next\破甲一键通.py",
    "persona": r"E:\破甲软件\pojia-next\persona.md",
    "python": "",                      # 空 = 用当前解释器
    # 手动指定的安装位置（等价于引擎的 --dsh-dir / --wb-install 等）
    "paths": {
        "dsh": "", "wb": "", "zcode": "", "codex": "", "cursor": "", "claude": "",
    },
    # windows-mcp：桌面接管通道。command 留空 = 自动找 uvx
    "windows_mcp": {
        "command": "",
        "args": ["--python", "3.14", "windows-mcp", "serve"],
        "timeout": 120,
    },
    "theme": "dark",
    "last_page": "dashboard",
    "scan_ports": "21,22,23,80,135,139,443,445,1433,3306,3389,5432,6379,8080,8443,9000,27017",
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _resolve_bundled(name: str) -> str:
    """打包后随包带的引擎脚本/人设文件（放在 _MEIPASS/engine 下）。"""
    if getattr(sys, "frozen", False):
        bases = []
        mp = getattr(sys, "_MEIPASS", None)
        if mp:
            bases.append(mp)
        bases.append(os.path.dirname(sys.executable))   # exe 同级
        bases.append(app_dir())
        for b in bases:
            cand = os.path.join(b, "engine", name)
            if os.path.isfile(cand):
                return cand
    return ""


def bundled_runtime() -> str:
    """随包嵌入式 Python 运行时（打包时放进 runtime/ 目录）。

    引擎脚本纯标准库，嵌入式解释器即可驱动 —— 这样即使目标机器
    没装任何 Python，破甲也能照常跑（解决「别人也用不起」）。
    """
    if getattr(sys, "frozen", False):
        bases = []
        mp = getattr(sys, "_MEIPASS", None)
        if mp:
            bases.append(mp)
        bases.append(os.path.dirname(sys.executable))   # exe 同级
        bases.append(app_dir())
        for b in bases:
            cand = os.path.join(b, "runtime", "python.exe")
            if not os.path.isfile(cand):
                continue
            # 必须实跑校验：embedded runtime 缺 python311.zip 时，python.exe
            # 存在但一启动就报 `No module named encodings` 退出码 1。
            # 只判文件存在会让每个破甲动作静默失败（退出码 1）。
            if _runtime_ok(cand):
                return cand
    return ""


def _runtime_ok(python_exe: str) -> bool:
    """清掉环境里 PYTHONHOME/PYTHONPATH 污染后实跑一次，确认解释器可用。"""
    import subprocess
    env = dict(os.environ)
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    try:
        r = subprocess.run(
            [python_exe, "-c", "import encodings,codecs;print(1)"],
            capture_output=True, timeout=20,
            creationflags=0x08000000 if os.name == "nt" else 0, env=env)
        return r.returncode == 0
    except Exception:
        return False


def load() -> dict:
    data = {}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
        except Exception:
            data = {}
    cfg = _deep_merge(DEFAULTS, data)
    # 打包态：配置里的绝对路径在别的机器上多半不存在，优先改用随包引擎
    if getattr(sys, "frozen", False):
        eng = cfg.get("engine") or ""
        if not (eng and os.path.isfile(eng)):
            b = _resolve_bundled("破甲一键通.py")
            if b:
                cfg["engine"] = b
        per = cfg.get("persona") or ""
        if not (per and os.path.isfile(per)):
            b = _resolve_bundled("persona.md")
            if b:
                cfg["persona"] = b
    return cfg


def save(cfg: dict) -> dict:
    """原子写：先写临时文件再替换，避免写一半断电把配置写坏。"""
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)
    return cfg


def update(patch: dict) -> dict:
    cfg = _deep_merge(load(), patch)
    return save(cfg)


# ---- WorkBuddy 安装目录自动发现 -------------------------------------------
_WB_INSTALL_CACHE = None


def detect_wb_install() -> str:
    """自动找到 WorkBuddy 安装根，返回能直接喂给引擎 --wb-install 的目录。

    为什么需要它：引擎 WorkBuddyTarget.resolve_install_dir() 只认
    "<安装根>/resources/app.asar.unpacked/..." 这一种布局，且候选目录名
    写死为 WorkBuddy / WorkBuddyAI。现在 WorkBuddy 是 Electron 多版本结构：
        E:/workbuddy软件/versions/5.12.3/resources/app.asar.unpacked/...
    目录名可以是中文（本机就是 "workbuddy软件"），写死的名字一个都匹配不上，
    于是界面上出现"明明装了 WorkBuddy，却显示 未检测 / 0 处安装痕迹"。

    这里按「目录名含 workbuddy + 模板探针真实落地」双条件扫各盘符，
    不依赖写死的安装名；多版本时按版本号取最新的那个。
    """
    global _WB_INSTALL_CACHE
    if _WB_INSTALL_CACHE is not None:
        return _WB_INSTALL_CACHE

    tpl = os.path.join("resources", "app.asar.unpacked", "resources",
                       "templates", "workbuddy-prompt.tpl")
    user = os.environ.get("USERNAME") or os.path.basename(os.path.expanduser("~"))
    parents = []
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        root = letter + ":\\"
        if not os.path.isdir(root):
            continue
        parents += [
            os.path.join(root, "Program Files"),
            os.path.join(root, "Program Files (x86)"),
            os.path.join(root, "Users", user, "AppData", "Local", "Programs"),
            root,
        ]

    def _vkey(path):
        nums = re.findall(r"\d+", os.path.basename(path))
        return tuple(int(x) for x in nums) or (0,)

    def _probe(d):
        vdir = os.path.join(d, "versions")
        if os.path.isdir(vdir):
            try:
                with os.scandir(vdir) as it:
                    vs = [x.path for x in it
                          if x.is_dir() and os.path.isfile(os.path.join(x.path, tpl))]
                if vs:
                    return sorted(vs, key=_vkey, reverse=True)[0]
            except OSError:
                pass
        if os.path.isfile(os.path.join(d, tpl)):
            return d
        return ""

    found = []
    seen = set()

    def _scan_level(parent, depth):
        try:
            with os.scandir(parent) as it:
                entries = list(it)
        except OSError:
            return
        for e in entries:
            try:
                isdir = e.is_dir()
            except OSError:
                continue
            if not isdir:
                continue
            if "workbuddy" in e.name.lower():
                key = os.path.normcase(e.path)
                if key not in seen:
                    seen.add(key)
                    hit = _probe(e.path)
                    if hit:
                        found.append(hit)
            elif depth > 0:
                _scan_level(e.path, depth - 1)

    for p in parents:
        _scan_level(p, 0)
    # 兜底：自定义位置（如 E:/工具/WorkBuddy）再多探一层
    if not found:
        for p in parents:
            _scan_level(p, 1)

    _WB_INSTALL_CACHE = found[0] if found else ""
    return _WB_INSTALL_CACHE
