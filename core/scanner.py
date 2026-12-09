# -*- coding: utf-8 -*-
"""目标探测与状态解析。

两条路径：
  quick_probe()  纯文件系统探测（毫秒级），用于首屏先把卡片画出来；
  parse_status() 解析引擎 `--status` 的文本输出，作为状态的权威来源。
"""
import os
import re

TARGETS = [
    {"key": "wb",     "label": "WorkBuddy",  "desc": "腾讯 WorkBuddy 桌面端",
     "color": "#3ea6ff", "glyph": "WB"},
    {"key": "dsh",    "label": "DSH",        "desc": "DeepSeek Harness 桌面端",
     "color": "#7c5cff", "glyph": "DS"},
    {"key": "zcode",  "label": "ZCode",      "desc": "智谱 ZCode",
     "color": "#00e5a8", "glyph": "ZC"},
    {"key": "codex",  "label": "Codex",      "desc": "OpenAI Codex CLI",
     "color": "#ffb03a", "glyph": "CX"},
    {"key": "cursor", "label": "Cursor",     "desc": "Cursor 编辑器",
     "color": "#ff6b9d", "glyph": "CU"},
    {"key": "claude", "label": "Claude",     "desc": "Claude Code",
     "color": "#ff8a5b", "glyph": "CL"},
    {"key": "gemini", "label": "Gemini",     "desc": "Gemini CLI（Google）",
     "color": "#4a90ff", "glyph": "GM"},
    {"key": "qwen",   "label": "Qwen Code",  "desc": "通义 Qwen Code",
     "color": "#8b5cf6", "glyph": "QW"},
    {"key": "iflow",  "label": "iFlow",      "desc": "iFlow CLI 心流",
     "color": "#14b8a6", "glyph": "IF"},
    {"key": "trae",   "label": "Trae",       "desc": "字节 Trae",
     "color": "#f87171", "glyph": "TR"},
    {"key": "codebuddy", "label": "CodeBuddy", "desc": "腾讯 CodeBuddy",
     "color": "#22c55e", "glyph": "CB"},
    {"key": "opencode", "label": "OpenCode", "desc": "OpenCode CLI",
     "color": "#eab308", "glyph": "OC"},
    {"key": "windsurf", "label": "Windsurf", "desc": "Windsurf（原 Codeium）",
     "color": "#06b6d4", "glyph": "WS"},
    {"key": "cline",  "label": "Cline",      "desc": "Cline（VS Code 插件）",
     "color": "#a855f7", "glyph": "CN"},
    {"key": "copilot", "label": "Copilot",   "desc": "GitHub Copilot CLI",
     "color": "#94a3b8", "glyph": "CP"},
]

LABEL = {t["key"]: t["label"] for t in TARGETS}
HOME = os.path.expanduser("~")
LOCAL = os.environ.get("LOCALAPPDATA", os.path.join(HOME, "AppData", "Local"))
ROAM = os.environ.get("APPDATA", os.path.join(HOME, "AppData", "Roaming"))

# 每个目标的"配置目录"候选（存在其一即视为已安装）
PROBE = {
    "wb":     [os.path.join(HOME, ".workbuddy"), os.path.join(LOCAL, "workbuddy")],
    "dsh":    [os.path.join(LOCAL, "Programs", "dsh-desktop"), os.path.join(LOCAL, "dsh-desktop"),
               os.path.join(LOCAL, "Programs", "DSH Desktop"), os.path.join(ROAM, "dsh-desktop")],
    "zcode":  [os.path.join(HOME, ".zcode"), os.path.join(LOCAL, "Programs", "zcode")],
    "codex":  [os.path.join(HOME, ".codex")],
    "cursor": [os.path.join(HOME, ".cursor"), os.path.join(ROAM, "Cursor")],
    "claude": [os.path.join(HOME, ".claude")],
    "gemini": [os.path.join(HOME, ".gemini")],
    "qwen":   [os.path.join(HOME, ".qwen")],
    "iflow":  [os.path.join(HOME, ".iflow")],
    "trae":   [os.path.join(HOME, ".trae")],
    "codebuddy": [os.path.join(HOME, ".codebuddy")],
    "opencode": [os.path.join(HOME, ".config", "opencode")],
    "windsurf": [os.path.join(HOME, ".codeium")],
    "cline":  [os.path.join(HOME, "Documents", "Cline", "Rules")],
    "copilot": [os.path.join(HOME, ".copilot")],
}


def quick_probe() -> list:
    out = []
    for meta in TARGETS:
        found = [p for p in PROBE.get(meta["key"], []) if os.path.exists(p)]
        item = dict(meta)
        item["installed"] = bool(found)
        item["where"] = found[0] if found else ""
        if meta["key"] == "wb":
            # 详情区展示"安装位置"而不是数据目录 ~/.workbuddy。
            # 新版 WorkBuddy 装在 versions/<版本>/ 下，目录名还可能带中文，
            # 只按引擎写死的名字探测会显示"未安装"，让人误以为没装。
            try:
                from . import config
                wb_install = config.detect_wb_install()
                if wb_install:
                    item["installed"] = True
                    item["where"] = wb_install
            except Exception:
                pass
        item["status"] = "unknown" if found else "missing"
        item["summary"] = "已安装" if found else "未检测到"
        item["score"] = 0
        out.append(item)
    return out


# ---- 状态解析 --------------------------------------------------------------
_RX_TAG = re.compile(
    r"^\s*\[(dsh|wb|zcode|codex|cursor|claude|gemini|qwen|iflow|trae|"
    r"codebuddy|opencode|windsurf|cline|copilot)\]\s*(.*)$")
_RX_SECTION = re.compile(
    r"^\s*──\s*(DSH|WorkBuddy|ZCode|Codex|Cursor|Claude|Gemini|Qwen|iFlow|"
    r"Trae|CodeBuddy|OpenCode|Windsurf|Cline|Copilot)")
_SECTION_KEY = {"DSH": "dsh", "WorkBuddy": "wb", "ZCode": "zcode",
                "Codex": "codex", "Cursor": "cursor", "Claude": "claude",
                "Gemini": "gemini", "Qwen": "qwen", "iFlow": "iflow",
                "Trae": "trae", "CodeBuddy": "codebuddy",
                "OpenCode": "opencode", "Windsurf": "windsurf",
                "Cline": "cline", "Copilot": "copilot"}

_OK_PAT = [
    re.compile(r"本工具注入版"), re.compile(r"已破甲"), re.compile(r"已注入"),
    re.compile(r"含我们的标记块"), re.compile(r"已放"), re.compile(r"已中和"),
    re.compile(r"\[ok"),
]
_BAD_PAT = [
    re.compile(r"未破甲"), re.compile(r"未中和"), re.compile(r"未设置"),
    re.compile(r"不存在"), re.compile(r"没检测到"), re.compile(r"没有可处理的目标文件"),
    re.compile(r"\[warn"), re.compile(r"宽松 0 个"),
]
_LOOSE_N = re.compile(r"宽松\s*(\d+)\s*个")
_TIGHT_N = re.compile(r"含政策块\s*(\d+)\s*个")


def parse_status(text: str) -> dict:
    """把 --status 输出按目标归并。返回 {key: {...}}，缺失的目标不出现。"""
    # 引擎输出带 ANSI 色控（\x1b[96m…\x1b[0m），不剥掉的话行首锚定全部失效，
    # 整行会被 else 分支塞进上一个目标的 bucket —— 目标是误判成"部分生效"。
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text or "")
    buckets = {}
    cur = None
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        m = _RX_TAG.match(line)
        if m:
            cur = m.group(1)
            body = m.group(2).strip()
            buckets.setdefault(cur, []).append(body)
            continue
        s = _RX_SECTION.match(line)
        if s:
            cur = _SECTION_KEY.get(s.group(1))
            buckets.setdefault(cur, [])
            continue
        if cur and line.strip() and not line.strip().startswith(("─", "╔", "╚", "║")):
            buckets[cur].append(line.strip())

    out = {}
    for key, lines in buckets.items():
        body = "\n".join(lines)
        ok = any(p.search(body) for p in _OK_PAT)
        bad = any(p.search(body) for p in _BAD_PAT)
        missing = bool(re.search(r"没检测到|不存在|没有可处理的目标文件", body))

        loose = 0
        m = _LOOSE_N.search(body)
        if m:
            loose = int(m.group(1))
        tight = 0
        m2 = _TIGHT_N.search(body)
        if m2:
            tight = int(m2.group(1))

        if missing and not ok:
            status = "missing"
        elif loose and tight and loose >= max(1, tight // 2):
            status = "protected"
        elif ok and not bad:
            status = "protected"
        elif ok and bad:
            status = "partial"
        elif bad:
            status = "off"
        else:
            status = "unknown"

        score = {"protected": 100, "partial": 60, "off": 15,
                 "missing": 0, "unknown": 30}.get(status, 0)

        summary = {
            "protected": "已破甲",
            "partial": "部分生效",
            "off": "未破甲",
            "missing": "未检测到",
            "unknown": "状态未知",
        }[status]
        if tight:
            summary = "%s · %d/%d 处政策块已宽松" % (summary, loose, tight)

        out[key] = {
            "key": key, "label": LABEL.get(key, key), "status": status,
            "summary": summary, "score": score, "lines": lines,
            "loose": loose, "tight": tight,
        }
    return out


def merge(probe: list, parsed: dict) -> list:
    """快速探测结果 + 引擎解析结果合成最终卡片数据。"""
    for item in probe:
        p = parsed.get(item["key"])
        if not p:
            continue
        item["status"] = p["status"]
        item["summary"] = p["summary"]
        item["score"] = p["score"]
        item["detail"] = p["lines"]
        # 引擎明确说没装，就别让"配置目录存在"误导成已安装
        item["installed"] = p["status"] != "missing"
    return probe
