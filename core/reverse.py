# -*- coding: utf-8 -*-
"""逆向分析模块：熵分布图 / imphash / UPX 脱壳 / 反汇编 / 熔断修补点提示。

在 toolbox（指纹/PE/字符串/Hex）之上补两块：
1. 全文件熵曲线 —— 判断哪里是壳、哪里是真实代码
2. imphash 与导入表指纹 —— 同族样本比对
3. UPX 脱壳（调系统 upx，有就脱，没有给出明确提示）
4. 反汇编（capstone，可用时对入口点/指定节做 x86/x64 反汇编）
"""
import math
import os
import shutil
import subprocess
import tempfile


def entropy_map(path: str, chunks: int = 96) -> dict:
    """把文件切成 N 块算熵，得到整条熵曲线。

    壳/加密段熵 >7.2，代码段 5~6.5，全零/重复段接近 0。
    """
    size = os.path.getsize(path)
    if not size:
        return {"error": "空文件"}
    chunk = max(256, size // chunks)
    pts = []
    with open(path, "rb") as f:
        idx = 0
        while True:
            data = f.read(chunk)
            if not data:
                break
            counts = [0] * 256
            for b in data:
                counts[b] += 1
            n = len(data)
            e = 0.0
            for c in counts:
                if c:
                    p = c / n
                    e -= p * math.log2(p)
            pts.append({"off": idx, "e": round(e, 3)})
            idx += len(data)
    return {"size": size, "chunk": chunk, "points": pts,
            "max": max(p["e"] for p in pts), "avg": round(sum(p["e"] for p in pts) / len(pts), 3)}


def imphash(path: str) -> dict:
    try:
        import pefile
    except Exception:
        return {"error": "pefile 未安装"}
    try:
        pe = pefile.PE(path, fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
        return {"imphash": pe.get_imphash() or ""}
    except Exception as e:
        return {"error": "imphash 失败：%s（非 PE 或导入表损坏）" % e}


def unpack_upx(path: str) -> dict:
    """调系统 upx -d 脱壳；成功后输出脱壳文件路径。"""
    exe = shutil.which("upx") or shutil.which("upx.exe")
    if not exe:
        # 常见安装位置兜底
        for cand in (r"C:\Program Files\upx\upx.exe", r"C:\tools\upx\upx.exe"):
            if os.path.isfile(cand):
                exe = cand
                break
    if not exe:
        return {"error": "系统里没有 upx。去 https://github.com/upx/upx/releases 下载，"
                         "把 upx.exe 放进 PATH 或 C:\\tools\\upx\\ 后重试"}
    out = os.path.join(tempfile.gettempdir(),
                       os.path.splitext(os.path.basename(path))[0] + "_unpacked" +
                       os.path.splitext(path)[1])
    try:
        r = subprocess.run([exe, "-d", "-o", out, path], capture_output=True, timeout=120)
        text = (r.stdout + r.stderr).decode("utf-8", "replace")
        if r.returncode == 0 and os.path.isfile(out):
            from . import toolbox
            return {"ok": True, "out": out, "log": text[-1200:],
                    "hashes": toolbox.hashes(out)}
        return {"ok": False, "error": "upx 退出码 %d：%s" % (r.returncode, text[-500:])}
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}


def _rva_to_off(path: str, rva: int) -> int:
    """把 PE 的 RVA 换算成文件偏移（反汇编入口点用）。"""
    try:
        import pefile
        pe = pefile.PE(path, fast_load=True)
        for sec in pe.sections:
            va = sec.VirtualAddress
            if va <= rva < va + sec.Misc_VirtualSize:
                return sec.PointerToRawData + (rva - va)
    except Exception:
        pass
    return rva  # 换算不了就当文件偏移用


def disasm(path: str, offset: int = 0, count: int = 80, mode: str = "auto", rva: bool = False) -> dict:
    """capstone 反汇编：默认从文件 offset 开始线性反汇编。

    mode=auto 时按 PE Machine 选 x86/x64；裸二进制默认 x86。
    rva=True 时把 offset 当 PE 的 RVA 处理（入口点反汇编就传 entry RVA）。
    """
    try:
        import capstone as cs
    except Exception:
        return {"error": "capstone 未安装：先运行 pip install capstone 再用反汇编"}
    try:
        if rva and os.path.getsize(path) >= 0x100:
            offset = _rva_to_off(path, offset)
    except Exception:
        pass
    arch = cs.CS_ARCH_X86
    bits = 32
    if mode == "auto" and os.path.getsize(path) >= 0x100:
        with open(path, "rb") as f:
            f.seek(0x3c)
            peoff = int.from_bytes(f.read(4), "little")
            if 0 < peoff < os.path.getsize(path) - 6:
                f.seek(peoff)
                if f.read(4) == b"PE\0\0":
                    f.seek(peoff + 4)
                    machine = int.from_bytes(f.read(2), "little")
                    bits = 64 if machine == 0x8664 else 32
    elif mode == "64":
        bits = 64
    try:
        md = cs.Cs(arch, cs.CS_MODE_32 if bits == 32 else cs.CS_MODE_64)
        with open(path, "rb") as f:
            f.seek(max(0, offset))
            data = f.read(count * 16 + 64)
        out = []
        for i, ins in enumerate(md.disasm(data, offset)):
            out.append("%08x  %-22s %s %s" % (ins.address, ins.bytes.hex(), ins.mnemonic, ins.op_str))
            if len(out) >= count:
                break
        return {"bits": bits, "offset": offset, "rva": rva, "text": "\n".join(out) or "（无可解码指令）"}
    except Exception as e:
        return {"error": "反汇编失败：%s" % e}
