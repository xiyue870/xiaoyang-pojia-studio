# -*- coding: utf-8 -*-
"""抓取 POJIA Studio 窗口内容（PrintWindow，窗口被遮挡也能抓到）。

用法：python tools/snap.py logs/page_win.png
"""
import ctypes
import ctypes.wintypes as wt
import sys

from PIL import Image

TITLE = "小洋破甲 · XiaoYang PoJia"
u = ctypes.windll.user32
gdi = ctypes.windll.gdi32
u.SetProcessDPIAware()


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long), ("biPlanes", ctypes.c_ushort),
                ("biBitCount", ctypes.c_ushort), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


def snap(hwnd, w, h):
    hdc = u.GetWindowDC(hwnd)
    mdc = gdi.CreateCompatibleDC(hdc)
    bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
    gdi.SelectObject(mdc, bmp)
    # PW_RENDERFULLCONTENT = 2：WebView2 走 DirectComposition，普通 PrintWindow 抓到的是空白
    ok = u.PrintWindow(hwnd, mdc, 2)
    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth, bi.biHeight = w, -h
    bi.biPlanes, bi.biBitCount = 1, 32
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    gdi.DeleteObject(bmp)
    gdi.DeleteDC(mdc)
    u.ReleaseDC(hwnd, hdc)
    return ok, img


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "logs/window.png"
    hwnd = u.FindWindowW(None, TITLE)
    if not hwnd:
        print("窗口不存在")
        return 2
    r = RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    ok, img = snap(hwnd, w, h)
    img.save(out)
    print("hwnd=%s rect=%s,%s %dx%s printwindow=%s -> %s" % (hwnd, r.left, r.top, w, h, ok, out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
