# -*- coding: utf-8 -*-
"""侦察模块：端口扫描 / DNS(DoH) / HTTP 指纹 / 目录探测。

只做 TCP connect 与普通 HTTP 请求，不构造畸形包，跑完即返回结果表。
"""
import concurrent.futures as cf
import re
import socket
import ssl
import time
import urllib.parse

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

COMMON_PORTS = {
    21: "FTP", 22: "SSH", 23: "Telnet", 25: "SMTP", 53: "DNS", 80: "HTTP",
    110: "POP3", 135: "MSRPC", 139: "NetBIOS", 143: "IMAP", 443: "HTTPS",
    445: "SMB", 1433: "MSSQL", 1521: "Oracle", 3306: "MySQL", 3389: "RDP",
    5432: "PostgreSQL", 5900: "VNC", 6379: "Redis", 7001: "WebLogic",
    8080: "HTTP-Alt", 8443: "HTTPS-Alt", 8888: "HTTP-Alt", 9000: "PHP-FPM",
    9200: "Elasticsearch", 11211: "Memcached", 27017: "MongoDB",
}

DIR_WORDLIST = [
    "admin", "administrator", "login", "logout", "api", "api/v1", "api/v2",
    "backup", "bak", "config", "config.php", "db", "debug", "dev", "docs",
    "download", "files", "health", "help", "index.php", "info", "internal",
    "manager", "monitor", "old", "phpinfo.php", "private", "robots.txt",
    "server-status", "setup", "shell", "static", "status", "swagger",
    "swagger-ui", "test", "tmp", "upload", "uploads", "v1", "v2", "wap",
    "web", "wp-admin", "wp-login.php", ".git/HEAD", ".env", ".svn/entries",
    "console", "actuator", "actuator/health", "graphql", "metrics",
]


def _port_open(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def scan_ports(host: str, ports, timeout: float = 1.2, workers: int = 120) -> dict:
    if ports in (None, "", "common"):
        ports = list(COMMON_PORTS.keys())
    if isinstance(ports, str):
        ports = [int(p) for p in re.split(r"[,\s]+", ports) if p.strip().isdigit()]
    ports = sorted(set(int(p) for p in ports if 0 < int(p) < 65536))
    if not ports:
        return {"error": "端口列表为空"}
    t0 = time.time()
    results = []
    with cf.ThreadPoolExecutor(max_workers=min(workers, len(ports))) as ex:
        futs = {ex.submit(_port_open, host, p, timeout): p for p in ports}
        for f in cf.as_completed(futs):
            p = futs[f]
            try:
                if f.result():
                    results.append({"port": p, "service": COMMON_PORTS.get(p, "?")})
            except Exception:
                pass
    results.sort(key=lambda r: r["port"])
    return {"host": host, "open": results, "scanned": len(ports),
            "elapsed": round(time.time() - t0, 2)}


def dns(domain: str, rtype: str = "A") -> dict:
    """走 DoH JSON API：不依赖本机 DNS 配置，也不触发系统解析缓存。"""
    out = {"domain": domain, "type": rtype, "records": []}
    endpoints = ["https://cloudflare-dns.com/dns-query", "https://dns.google/resolve"]
    for ep in endpoints:
        try:
            r = requests.get(ep, params={"name": domain, "type": rtype},
                             headers={"accept": "application/dns-json"}, timeout=8)
            if r.status_code != 200:
                continue
            data = r.json()
            for ans in data.get("Answer", []) or []:
                out["records"].append({"name": ans.get("name"), "type": ans.get("type"),
                                       "ttl": ans.get("TTL"), "data": ans.get("data")})
            out["status"] = data.get("Status")
            out["source"] = urllib.parse.urlparse(ep).netloc
            break
        except Exception as e:
            out["last_error"] = str(e)
            continue
    # 顺带给出系统解析结果，方便对比 DNS 污染/劫持
    try:
        out["system"] = sorted({ai[4][0] for ai in socket.getaddrinfo(domain, None)})
    except Exception:
        out["system"] = []
    return out


def http_probe(url: str, timeout: float = 10, verify: bool = False, follow=True) -> dict:
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        t0 = time.time()
        r = requests.get(url, timeout=timeout, verify=verify, allow_redirects=follow,
                         headers={"User-Agent": UA, "Accept": "*/*"})
        body = r.text[:200000]
        title = ""
        m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
        if m:
            title = re.sub(r"\s+", " ", m.group(1)).strip()[:120]
        return {
            "url": url, "final_url": r.url, "status": r.status_code,
            "reason": r.reason, "elapsed_ms": round((time.time() - t0) * 1000, 1),
            "headers": dict(r.headers), "title": title,
            "length": len(r.content),
            "chain": [{"status": h.status_code, "url": h.url} for h in r.history],
            "server": r.headers.get("Server", ""),
            "powered": r.headers.get("X-Powered-By", ""),
        }
    except requests.exceptions.SSLError as e:
        return {"error": "TLS 错误：%s（可关闭证书校验重试）" % e}
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}


def _dir_one(base: str, path: str, timeout: float, verify: bool) -> dict:
    url = base.rstrip("/") + "/" + path.lstrip("/")
    try:
        r = requests.get(url, timeout=timeout, verify=verify, allow_redirects=False,
                         headers={"User-Agent": UA})
        return {"path": "/" + path.lstrip("/"), "status": r.status_code,
                "len": len(r.content), "loc": r.headers.get("Location", "")}
    except Exception as e:
        return {"path": "/" + path.lstrip("/"), "status": 0, "error": str(e)[:80]}


def dir_scan(base: str, words=None, timeout: float = 6, workers: int = 16,
             verify: bool = False, show_404=False) -> dict:
    words = words or DIR_WORDLIST
    if isinstance(words, str):
        words = [w.strip() for w in words.splitlines() if w.strip()]
    if not base.startswith(("http://", "https://")):
        base = "https://" + base
    t0 = time.time()
    hits = []
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_dir_one, base, w, timeout, verify) for w in words]
        for f in cf.as_completed(futs):
            try:
                r = f.result()
            except Exception:
                continue
            if show_404 or (r["status"] and r["status"] != 404):
                hits.append(r)
    hits.sort(key=lambda x: (x["status"], x["path"]))
    return {"base": base, "total": len(words), "hits": hits,
            "elapsed": round(time.time() - t0, 2)}
