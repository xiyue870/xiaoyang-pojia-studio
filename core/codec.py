# -*- coding: utf-8 -*-
"""编解码工具箱：Base64 / Hex / URL / HTML / JWT / 压缩流 / ROT / 进制转换。

原则：解码失败要把真实原因返回给界面，不吞异常、不返回空串冒充成功。
"""
import base64
import binascii
import gzip
import html
import json
import urllib.parse
import zlib


def b64e(s: str) -> str:
    return base64.b64encode(s.encode("utf-8")).decode("ascii")


def b64d(s: str) -> str:
    raw = s.strip()
    # 容忍 URL-safe 变体与缺失的 padding
    raw = raw.replace("-", "+").replace("_", "/")
    raw += "=" * (-len(raw) % 4)
    return base64.b64decode(raw, validate=False).decode("utf-8", "replace")


def b64url_e(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode("utf-8")).decode("ascii").rstrip("=")


def b64url_d(s: str) -> str:
    raw = s.strip() + "=" * (-len(s.strip()) % 4)
    return base64.urlsafe_b64decode(raw).decode("utf-8", "replace")


def hexe(s: str, sep: str = " ") -> str:
    return sep.join("%02x" % b for b in s.encode("utf-8"))


def hexd(s: str) -> str:
    raw = "".join(ch for ch in s if ch.lower() in "0123456789abcdef")
    if len(raw) % 2:
        raw = raw[:-1]
    return bytes.fromhex(raw).decode("utf-8", "replace")


def urle(s: str) -> str:
    return urllib.parse.quote(s, safe="")


def urld(s: str) -> str:
    return urllib.parse.unquote(s)


def urld_plus(s: str) -> str:
    return urllib.parse.unquote_plus(s)


def htmle(s: str) -> str:
    return html.escape(s)


def htmld(s: str) -> str:
    return html.unescape(s)


def rot13(s: str) -> str:
    out = []
    for ch in s:
        if "a" <= ch <= "z":
            out.append(chr((ord(ch) - 97 + 13) % 26 + 97))
        elif "A" <= ch <= "Z":
            out.append(chr((ord(ch) - 65 + 13) % 26 + 65))
        else:
            out.append(ch)
    return "".join(out)


def gz_e(s: str) -> str:
    return base64.b64encode(gzip.compress(s.encode("utf-8"))).decode("ascii")


def gz_d(s: str) -> str:
    return gzip.decompress(base64.b64decode(s.strip())).decode("utf-8", "replace")


def zlib_e(s: str) -> str:
    return base64.b64encode(zlib.compress(s.encode("utf-8"))).decode("ascii")


def zlib_d(s: str) -> str:
    return zlib.decompress(base64.b64decode(s.strip())).decode("utf-8", "replace")


def uni_e(s: str) -> str:
    return s.encode("unicode_escape").decode("ascii")


def uni_d(s: str) -> str:
    return s.encode("ascii", "backslashreplace").decode("unicode_escape")


def bin_e(s: str) -> str:
    return " ".join(format(b, "08b") for b in s.encode("utf-8"))


def bin_d(s: str) -> str:
    bits = "".join(ch for ch in s if ch in "01")
    if len(bits) % 8:
        bits = bits[:len(bits) // 8 * 8]
    return bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)).decode("utf-8", "replace")


def ascii85_e(s: str) -> str:
    return base64.a85encode(s.encode("utf-8")).decode("ascii")


def ascii85_d(s: str) -> str:
    return base64.a85decode(s.strip()).decode("utf-8", "replace")


OPS = {
    "b64e": ("Base64 编码", b64e), "b64d": ("Base64 解码", b64d),
    "b64url_e": ("Base64URL 编码", b64url_e), "b64url_d": ("Base64URL 解码", b64url_d),
    "hexe": ("Hex 编码", hexe), "hexd": ("Hex 解码", hexd),
    "urle": ("URL 编码", urle), "urld": ("URL 解码", urld), "urld_plus": ("URL+ 解码", urld_plus),
    "htmle": ("HTML 转义", htmle), "htmld": ("HTML 还原", htmld),
    "rot13": ("ROT13", rot13),
    "gzip_e": ("Gzip+B64 压缩", gz_e), "gzip_d": ("Gzip+B64 解压", gz_d),
    "zlib_e": ("Zlib+B64 压缩", zlib_e), "zlib_d": ("Zlib+B64 解压", zlib_d),
    "uni_e": ("Unicode 转义", uni_e), "uni_d": ("Unicode 还原", uni_d),
    "bin_e": ("二进制", bin_e), "bin_d": ("二进制还原", bin_d),
    "a85e": ("ASCII85 编码", ascii85_e), "a85d": ("ASCII85 解码", ascii85_d),
    "jwt": ("JWT 解析", None),
}


def _b64pad(part: str) -> str:
    part = part.replace("-", "+").replace("_", "/")
    return part + "=" * (-len(part) % 4)


def jwt_decode(token: str) -> dict:
    parts = token.strip().split(".")
    if len(parts) < 2:
        raise ValueError("不是 JWT：需要至少 header.payload 两段")
    header = json.loads(base64.b64decode(_b64pad(parts[0])).decode("utf-8", "replace"))
    payload = json.loads(base64.b64decode(_b64pad(parts[1])).decode("utf-8", "replace"))
    notes = []
    alg = str(header.get("alg", "")).lower()
    if alg in ("none", ""):
        notes.append("alg 为空或 none —— 服务端若未强制校验算法，可直接去掉签名段提交")
    if alg.startswith("hs"):
        notes.append("HMAC 系列：签名密钥可离线爆破（hashcat -m 16500）")
    for k in ("exp", "iat", "nbf"):
        if isinstance(payload.get(k), (int, float)):
            import datetime
            payload[k + "_human"] = datetime.datetime.fromtimestamp(payload[k]).strftime("%Y-%m-%d %H:%M:%S")
    return {"header": header, "payload": payload,
            "signature": parts[2] if len(parts) > 2 else "(无签名段)",
            "notes": notes}


def run(op: str, text: str) -> dict:
    if op not in OPS:
        return {"error": "未知操作：%s" % op}
    try:
        if op == "jwt":
            return {"ok": True, "out": json.dumps(jwt_decode(text), ensure_ascii=False, indent=2)}
        name, fn = OPS[op]
        return {"ok": True, "out": fn(text), "op": name}
    except (binascii.Error, ValueError, OSError, UnicodeDecodeError) as e:
        return {"error": "%s 失败：%s: %s" % (OPS[op][0], type(e).__name__, e)}
    except Exception as e:
        return {"error": "%s 失败：%s" % (OPS[op][0], e)}


def auto_decode(text: str) -> list:
    """自动识别：把能成功解出可打印内容的候选排在前面。"""
    cands = []
    for op in ("b64d", "hexd", "urld", "htmld", "b64url_d", "gzip_d", "zlib_d", "a85d"):
        r = run(op, text)
        if r.get("ok"):
            out = r["out"]
            printable = sum(1 for c in out[:200] if c.isprintable() or c in "\r\n\t")
            if out and printable / max(1, len(out[:200])) > 0.85:
                cands.append({"op": op, "name": OPS[op][0], "out": out[:4000]})
    return cands
