# -*- coding: utf-8 -*-
"""文件分析：哈希 / 熵 / 魔数 / PE 结构 / 导入表 / 字符串 / 十六进制视图。"""
import datetime
import hashlib
import math
import os
import re
import struct

MAGIC = [
    (b"MZ", "PE / DOS 可执行"),
    (b"\x7fELF", "ELF 可执行"),
    (b"\xca\xfe\xba\xbe", "Mach-O / Java class"),
    (b"PK\x03\x04", "ZIP / APK / JAR / DOCX"),
    (b"\x1f\x8b", "GZIP"),
    (b"Rar!", "RAR 压缩包"),
    (b"7z\xbc\xaf\x27\x1c", "7-Zip"),
    (b"%PDF", "PDF 文档"),
    (b"\x89PNG", "PNG 图片"),
    (b"\xff\xd8\xff", "JPEG 图片"),
    (b"GIF8", "GIF 图片"),
    (b"SQLite format 3", "SQLite 数据库"),
    (b"\xd0\xcf\x11\xe0", "OLE / Office 旧格式"),
    (b"dex\n", "Android DEX"),
    (b"\x03\x00\x08\x00", "Android binary XML"),
    (b"ID3", "MP3 音频"),
    (b"OggS", "OGG 音频"),
    (b"RIFF", "RIFF / WAV / AVI"),
    (b"\x00asm", "WebAssembly"),
    (b"!<arch>", "静态库 ar"),
]

SUSPECT_IMPORTS = {
    "VirtualAlloc", "VirtualAllocEx", "VirtualProtect", "VirtualProtectEx",
    "WriteProcessMemory", "ReadProcessMemory", "CreateRemoteThread",
    "CreateRemoteThreadEx", "NtCreateThreadEx", "RtlCreateUserThread",
    "QueueUserAPC", "SetWindowsHookEx", "GetAsyncKeyState", "GetKeyState",
    "OpenProcess", "AdjustTokenPrivileges", "LookupPrivilegeValue",
    "IsDebuggerPresent", "CheckRemoteDebuggerPresent", "NtQueryInformationProcess",
    "OutputDebugString", "LoadLibraryA", "LoadLibraryW", "GetProcAddress",
    "WinExec", "ShellExecuteA", "ShellExecuteW", "URLDownloadToFileA",
    "InternetOpenA", "InternetReadFile", "WinHttpOpen", "socket", "connect",
    "CreateServiceA", "StartServiceA", "RegSetValueExA", "RegCreateKeyExA",
    "CryptEncrypt", "CryptDecrypt", "SetFileAttributesA", "DeleteFileA",
}

PACKER_HINTS = {
    "UPX0": "UPX", "UPX1": "UPX", "UPX2": "UPX", ".aspack": "ASPack",
    ".adata": "ASPack", ".themida": "Themida", ".vmp0": "VMProtect",
    ".vmp1": "VMProtect", "enigma1": "Enigma", ".petite": "Petite",
    ".MPRESS1": "MPRESS", ".MPRESS2": "MPRESS", ".nsp0": "NsPack",
}


def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    n = len(data)
    e = 0.0
    for c in counts:
        if c:
            p = c / n
            e -= p * math.log2(p)
    return round(e, 4)


def hashes(path: str) -> dict:
    md5 = hashlib.md5()
    sha1 = hashlib.sha1()
    sha256 = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            md5.update(chunk)
            sha1.update(chunk)
            sha256.update(chunk)
    return {"size": size, "md5": md5.hexdigest(), "sha1": sha1.hexdigest(),
            "sha256": sha256.hexdigest()}


def file_entropy(path: str, limit: int = 8 * 1024 * 1024) -> float:
    """头部 8MB 采样算熵：整文件读太慢，头部足以区分壳/压缩。"""
    with open(path, "rb") as f:
        return entropy(f.read(limit))


def sniff(path: str) -> str:
    with open(path, "rb") as f:
        head = f.read(16)
    for sig, name in MAGIC:
        if head.startswith(sig):
            return name
    try:
        head.decode("utf-8")
        return "文本 / 未知编码"
    except Exception:
        return "未知二进制"


def _pe_info(path: str) -> dict:
    try:
        import pefile
    except Exception:
        return {"error": "pefile 未安装"}
    try:
        pe = pefile.PE(path, fast_load=False)
    except Exception as e:
        return {"error": "PE 解析失败：%s" % e}

    ts = getattr(pe.FILE_HEADER, "TimeDateStamp", 0)
    try:
        ctime = datetime.datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        ctime = "非法时间戳(常见于伪造)"

    machine = {0x14c: "x86", 0x8664: "x64", 0xaa64: "ARM64", 0x1c0: "ARM"}.get(
        pe.FILE_HEADER.Machine, hex(pe.FILE_HEADER.Machine))
    subsystem = {2: "GUI", 3: "Console", 1: "Native"}.get(
        pe.OPTIONAL_HEADER.Subsystem, str(pe.OPTIONAL_HEADER.Subsystem))

    sections = []
    packers = set()
    for s in pe.sections:
        name = s.Name.rstrip(b"\x00").decode("latin-1", "replace")
        raw = s.SizeOfRawData
        data = s.get_data()[:1024 * 512]
        ent = entropy(data) if data else 0.0
        sections.append({
            "name": name, "vaddr": hex(s.VirtualAddress), "vsize": s.Misc_VirtualSize,
            "raw": raw, "entropy": ent,
            "flag": "高熵(疑似压缩/加密)" if ent > 7.2 and raw > 4096 else "",
        })
        if name in PACKER_HINTS:
            packers.add(PACKER_HINTS[name])

    imports, suspects = [], []
    if hasattr(pe, "DIRECTORY_ENTRY_IMPORT"):
        for entry in pe.DIRECTORY_ENTRY_IMPORT:
            dll = entry.dll.decode("latin-1", "replace")
            funcs = []
            for imp in entry.imports:
                fn = (imp.name or b"").decode("latin-1", "replace")
                if fn:
                    funcs.append(fn)
                    if fn in SUSPECT_IMPORTS:
                        suspects.append("%s!%s" % (dll, fn))
            imports.append({"dll": dll, "count": len(funcs), "funcs": funcs[:80]})

    resources = 0
    if hasattr(pe, "DIRECTORY_ENTRY_RESOURCE"):
        resources = len(pe.DIRECTORY_ENTRY_RESOURCE.entries)

    return {
        "machine": machine, "subsystem": subsystem, "timestamp": ctime,
        "entry": hex(pe.OPTIONAL_HEADER.AddressOfEntryPoint),
        "imagebase": hex(pe.OPTIONAL_HEADER.ImageBase),
        "dll": bool(pe.FILE_HEADER.Characteristics & 0x2000),
        "sections": sections, "imports": imports, "suspects": sorted(set(suspects)),
        "packers": sorted(packers), "resources": resources,
        # 节区数异常多/入口点落在最后一个节，也是加壳的常见特征
        "warnings": _pe_warnings(pe, sections, suspects),
    }


def _pe_warnings(pe, sections, suspects) -> list:
    w = []
    try:
        ep = pe.OPTIONAL_HEADER.AddressOfEntryPoint
        last = pe.sections[-1]
        if last.VirtualAddress <= ep < last.VirtualAddress + max(last.Misc_VirtualSize, 1):
            w.append("入口点位于最后一个节区（常见于加壳/自解压）")
    except Exception:
        pass
    if len(sections) == 0:
        w.append("没有节区（异常）")
    if len(suspects) >= 6:
        w.append("命中 %d 个敏感 API（进程注入/反调试/持久化方向）" % len(suspects))
    if any(s["entropy"] > 7.5 for s in sections):
        w.append("存在高熵节区，可能被压缩或加密")
    return w


_ASCII_RX = re.compile(rb"[\x20-\x7e]{4,}")
_WIDE_RX = re.compile(rb"(?:[\x20-\x7e]\x00){4,}")


def strings(path: str, minlen: int = 5, limit: int = 400, mode: str = "both") -> dict:
    with open(path, "rb") as f:
        data = f.read(32 * 1024 * 1024)  # 上限 32MB，避免大文件卡死
    out_a, out_w = [], []
    if mode in ("both", "ascii"):
        for m in _ASCII_RX.finditer(data):
            s = m.group().decode("latin-1")
            if len(s) >= minlen:
                out_a.append(s)
                if len(out_a) >= limit:
                    break
    if mode in ("both", "wide"):
        for m in _WIDE_RX.finditer(data):
            s = m.group().decode("utf-16le", "ignore")
            if len(s) >= minlen:
                out_w.append(s)
                if len(out_w) >= limit:
                    break
    urls = [s for s in out_a if re.match(r"^(https?|ftp)://", s)][:40]
    ips = [s for s in out_a if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", s)][:40]
    return {"ascii": out_a, "wide": out_w, "urls": urls, "ips": ips,
            "truncated": len(data) >= 32 * 1024 * 1024}


def hexdump(path: str, offset: int = 0, length: int = 2048) -> str:
    with open(path, "rb") as f:
        f.seek(max(0, offset))
        data = f.read(max(16, min(length, 64 * 1024)))
    lines = []
    base = max(0, offset)
    for i in range(0, len(data), 16):
        chunk = data[i:i + 16]
        hexpart = " ".join("%02x" % b for b in chunk)
        hexpart = hexpart.ljust(47)
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append("%08x  %s  |%s|" % (base + i, hexpart, text))
    return "\n".join(lines)


def analyze(path: str) -> dict:
    if not os.path.isfile(path):
        return {"error": "文件不存在：%s" % path}
    try:
        h = hashes(path)
        st = os.stat(path)
        data = {
            "path": path,
            "name": os.path.basename(path),
            "size": h["size"],
            "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "md5": h["md5"], "sha1": h["sha1"], "sha256": h["sha256"],
            "entropy": file_entropy(path),
            "type": sniff(path),
        }
        if data["type"].startswith("PE") or data["type"] == "PE / DOS 可执行":
            data["pe"] = _pe_info(path)
        return data
    except Exception as e:
        return {"error": "分析失败：%s" % e}
