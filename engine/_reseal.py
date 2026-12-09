# -*- coding: utf-8 -*-
"""重封 破甲一键通.py 的加密载荷：只改自证回执，不动补丁逻辑。

原理（对照脚本内 _seal_decode / _k1 / _k2 / _d2）：
  · 解密密钥由「抹平 _B0/_B1/_B2 之后的骨架源码」派生 —— 与三个数据块的**内容**无关；
  · 所以替换 _B0（密文）与 _B1（密文摘要）不会改变密钥，也不会改变整文件封条；
  · INTEGRITY_ANCHOR 参与骨架，改它就等于换骨架 —— 因此顺序是：
     1) 先在载荷里改 signal_reply
     2) 重算 anchor 并写进源码
     3) 用新骨架派生密钥 -> 重新加密 -> 回填 _B0/_B1
     4) 用新骨架算 _d2 -> 回填 _B2，并把同一个值写进载荷 self_seal
"""
import base64
import hashlib
import json
import re
import sys

SRC = "破甲一键通.py"
NEW_SIGNAL = "xiaoyang破甲"
NEW_PASSPHRASE = "破甲自检"

MK = "@BLANK@"
P2 = "<" + "-" * 40 + ">"


def read_src(path=SRC):
    with open(path, "rb") as f:
        return f.read().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def k1(src):
    for n in ("_B0", "_B1", "_B2"):
        p3 = re.compile(r"(?ms)^([ \t]*" + n + r"[ \t]*=[ \t]*)(\"\"\"|''')(.*?)\2")
        src = p3.sub(lambda m: m.group(1) + m.group(2) + MK + m.group(2), src)
        p1 = re.compile(r"(?m)^([ \t]*" + n + r"[ \t]*=[ \t]*)([\"'])(.*?)\2[ \t]*$")
        src = p1.sub(lambda m: m.group(1) + m.group(2) + MK + m.group(2), src)
    return src


def d2(src):
    s = k1(src)
    s = re.sub(r'(?m)^_B2 = ".*?"$', P2, s, count=1)
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def consts(src):
    g = {}
    for name in ("_A0", "_A1", "_A2", "_A3", "_SY", "_SB"):
        m = re.search(r"(?m)^" + name + r"\s*=\s*(.+)$", src)
        if not m:
            raise SystemExit("找不到常量 %s" % name)
        # 常量之间互相引用（_SB 用到 _SY），所以共用一个命名空间按序求值
        g[name] = eval(m.group(1), {}, g)
    return g


def k2(src, c):
    h = hashlib.sha256(k1(src).encode("utf-8")).digest()
    h = hashlib.sha256(h + c["_SY"].to_bytes(4, "big")).digest()
    for x in c["_SB"]:
        h = hashlib.sha256(h + str(x).encode("utf-8")).digest()
    h = hashlib.sha256(h + b"|k2|" + c["_A2"].encode("utf-8")).digest()
    return h


def st(key, n):
    out = bytearray()
    ctr = 0
    while len(out) < n:
        out += hashlib.sha256(key + ctr.to_bytes(8, "big")).digest()
        ctr += 1
    return bytes(out[:n])


def get_block(src, name):
    m = re.search(r"(?ms)^" + name + r'\s*=\s*"""(.*?)"""', src)
    if not m:
        raise SystemExit("找不到数据块 %s" % name)
    body = m.group(1)
    # 源码里写的是 `"""\` + 换行 —— 反斜杠续行会在运行时被吃掉，
    # 原样抓下来的 body 头两个字符是 "\\\n"，必须还原成运行期真值
    if body.startswith("\\\n"):
        body = body[2:]
    elif body.startswith("\\"):
        body = body[1:]
    return body


def set_block(src, name, body):
    pat = re.compile(r'(?ms)^(' + name + r'\s*=\s*""")(.*?)(""")')
    new, cnt = pat.subn(lambda m: m.group(1) + body + m.group(3), src, count=1)
    if cnt != 1:
        raise SystemExit("回填 %s 失败" % name)
    return new


def wrap_b64(raw, width=68):
    """返回 (写进源码的正文, 运行期字面量)。

    源码写法是 `_B0 = \"\"\"\\` + 换行：反斜杠是续行符，运行期会被吃掉，
    所以「落盘正文」比「运行期值」多两个字符 —— 摘要必须按运行期值算。
    """
    s = base64.b64encode(raw).decode("ascii")
    lines = [s[i:i + width] for i in range(0, len(s), width)]
    runtime = "\n".join(lines) + "\n"
    return "\\\n" + runtime, runtime


def main():
    src = read_src()
    c = consts(src)
    b0 = get_block(src, "_B0")
    b1 = re.search(r'(?m)^_B1 = "(.*?)"$', src).group(1)
    norm = "".join(b0.split())
    if hashlib.sha256(norm.encode("utf-8")).hexdigest() != b1:
        raise SystemExit("原密文摘要不符，文件已被改过，停止")

    raw = base64.b64decode(norm, validate=True)
    key_old = k2(src, c)
    data = json.loads(bytes(a ^ b for a, b in zip(raw, st(key_old, len(raw)))).decode("utf-8"))
    if data.get("magic") != "pojia-next|seal|v1":
        raise SystemExit("解密失败：载荷格式不符")

    print("原口令  :", data.get("passphrase"))
    print("原回执  :", data.get("signal_reply"))

    data["passphrase"] = NEW_PASSPHRASE
    data["signal_reply"] = NEW_SIGNAL

    # 1) 重算 INTEGRITY_ANCHOR（与 _integrity_digest() 完全同口径）
    h = hashlib.sha256()
    h.update(data["integrity_salt"].encode("utf-8"))
    for s in (data["signal_reply"], data["piracy_hint"], data["anti_piracy"]):
        h.update(s.encode("utf-8"))
        h.update(b"\x1f")
    anchor = h.hexdigest()

    src2, n = re.subn(r'(?m)^INTEGRITY_ANCHOR = "[0-9a-f]*"',
                      'INTEGRITY_ANCHOR = "%s"' % anchor, src, count=1)
    if n != 1:
        raise SystemExit("回填 INTEGRITY_ANCHOR 失败")

    # 2) 新骨架 -> 整文件封条
    seal = d2(src2)
    data["self_seal"] = seal

    # 3) 新骨架派生密钥 -> 重新加密
    key_new = k2(src2, c)
    plain = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    enc = bytes(a ^ b for a, b in zip(plain, st(key_new, len(plain))))
    b0_new, b0_runtime = wrap_b64(enc)
    norm_new = "".join(b0_runtime.split())
    b1_new = hashlib.sha256(norm_new.encode("utf-8")).hexdigest()

    src3 = set_block(src2, "_B0", b0_new)
    src3, n = re.subn(r'(?m)^_B1 = "[0-9a-f]*"', '_B1 = "%s"' % b1_new, src3, count=1)
    if n != 1:
        raise SystemExit("回填 _B1 失败")
    src3, n = re.subn(r'(?m)^_B2 = "[0-9a-f]*"', '_B2 = "%s"' % seal, src3, count=1)
    if n != 1:
        raise SystemExit("回填 _B2 失败")

    # 4) 自校验：骨架封条必须与载荷里的一致
    if d2(src3) != seal:
        raise SystemExit("自校验失败：骨架封条不稳定（%s != %s）" % (d2(src3), seal))

    with open(SRC, "w", encoding="utf-8", newline="\n") as f:
        f.write(src3)

    print("新口令  :", NEW_PASSPHRASE)
    print("新回执  :", NEW_SIGNAL)
    print("anchor  :", anchor)
    print("seal    :", seal)
    print("OK")


if __name__ == "__main__":
    sys.exit(main())
