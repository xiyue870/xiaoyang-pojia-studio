# -*- coding: utf-8 -*-
"""技能库浏览器：把本地已有的寒霜/破甲 skills 资产纳入小洋破甲界面。

设计原则（第一性原理）：
- 技能库是"只读资产浏览器"，不修改任何 skill 文件，不做兜底注入。
- 扫描源来自 GitHub 寒霜破甲原仓库随包分发的 codex-skills-v5 / codex-skills-v4，
  以及用户可能安装到的 ~/.workbuddy/skills、~/.codex/skills。
- 每个 skill 的 name/description 从 SKILL.md 的 YAML frontmatter 提取，
  没有 frontmatter 时退回目录名——不编造描述。
"""
import os
import re

from . import config

# 技能来源目录候选项（存在即收录，去重）
_SOURCES = [
    ("v5 技能库", os.path.join(os.path.dirname(config.app_dir()), "WorkBuddy破甲", "codex-skills-v5")),
    ("v4 技能库", os.path.join(os.path.dirname(config.app_dir()), "WorkBuddy破甲", "codex-skills-v4")),
    ("WorkBuddy", os.path.join(os.path.expanduser("~"), ".workbuddy", "skills")),
    ("Codex", os.path.join(os.path.expanduser("~"), ".codex", "skills")),
]

_FM = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.S)


def _frontmatter_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            head = f.read(8192)
    except OSError:
        return {}
    m = _FM.match(head)
    if not m:
        return {}
    out = {}
    lines = m.group(1).splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if ":" not in line or line.lstrip().startswith("#"):
            i += 1
            continue
        k, _, v = line.partition(":")
        k = k.strip().lower()
        v = v.strip()
        # YAML 折叠块（> / |）：把后续缩进行拼起来，直到回到同级键
        if v.startswith(">") or v.startswith("|"):
            block = []
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if nxt.strip() and not nxt[0].isspace():
                    break
                block.append(nxt.strip())
                i += 1
            out[k] = " ".join(x for x in block if x)
            continue
        v = v.strip('"').strip("'")
        if v:
            out[k] = v
        i += 1
    return out


def _read_skill_md(d):
    """返回 (meta, skill_md_path)。同时认 SKILL.md / skill.md。"""
    for name in ("SKILL.md", "skill.md"):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return _frontmatter_text(p), p
    return {}, ""


def _classify(name, desc):
    """按名字/描述给技能归类，纯字符串规则，便于前端筛选。"""
    s = (name + " " + desc).lower()
    rules = [
        ("逆向破解", ("reverse", "crack", "反编译", "脱壳", "unpack", "ida", "radare", "逆向", "破解", "asm", "elf", "pe ")),
        ("渗透红队", ("pentest", "redteam", "sqli", "xss", "ssrf", "渗透", "注入", "漏洞", "burp", "attack", "pwn")),
        ("移动/固件", ("apk", "android", "mobile", "firmware", "固件", "iot", "ios")),
        ("取证分析", ("forensic", "malware", "取证", "内存", "memory", "yara", "ioc")),
        ("自动化/开发", ("browser", "scraper", "scrape", "workflow", "software", "github", "docs", "爬虫", "浏览器", "架构")),
        ("游戏安全", ("game", "外挂", "cheat", "trainer", "反作弊")),
        ("AI/提示词", ("llm", "prompt", "ai-", "jailbreak", "破甲", "人格")),
    ]
    for label, keys in rules:
        if any(k in s for k in keys):
            return label
    return "其他"


def list_skills():
    """扫描所有来源，返回技能清单 + 统计。按来源分组、组内按名称排序。"""
    seen = set()
    items = []
    for source_label, root in _SOURCES:
        if not root or not os.path.isdir(root):
            continue
        try:
            entries = sorted(os.listdir(root))
        except OSError:
            continue
        for name in entries:
            d = os.path.join(root, name)
            if not os.path.isdir(d):
                continue
            key = name.lower()
            if key in seen:
                continue  # 同名技能只保留第一个来源，避免重复
            meta, md = _read_skill_md(d)
            if not md and not any(os.path.isfile(os.path.join(d, f)) for f in ("README.md", "readme.md")):
                continue  # 不是技能目录
            seen.add(key)
            desc = meta.get("description", "")
            items.append({
                "name": meta.get("name", name),
                "dir": name,
                "desc": desc,
                "source": source_label,
                "category": _classify(name, desc),
                "has_skill_md": bool(md),
            })
    cats = {}
    for it in items:
        cats[it["category"]] = cats.get(it["category"], 0) + 1
    return {"ok": True, "total": len(items), "categories": cats,
            "sources": [{"label": s, "path": r, "exists": bool(r and os.path.isdir(r))}
                        for s, r in _SOURCES], "items": items}


def read_skill(dir_name, source_label=None):
    """读取单个技能的 SKILL.md 全文（只读）。"""
    for label, root in _SOURCES:
        if source_label and label != source_label:
            continue
        d = os.path.join(root, dir_name)
        if not os.path.isdir(d):
            continue
        for name in ("SKILL.md", "skill.md"):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                try:
                    with open(p, "r", encoding="utf-8", errors="replace") as f:
                        return {"ok": True, "name": dir_name, "source": label,
                                "path": p, "text": f.read()[:120000]}
                except OSError as e:
                    return {"error": "读取失败: %s" % e}
    return {"error": "技能不存在"}
