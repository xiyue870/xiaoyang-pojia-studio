# -*- coding: utf-8 -*-
"""只抓目标进程的窗口内容（PrintWindow + PW_RENDERFULLCONTENT）。

用途：给 README 取干净的界面截图——屏幕区域截图会把桌面上的其它窗口、
文件名一并拍进去，公开出去等于泄露本机信息。PrintWindow 直接向窗口
要一份离屏渲染结果，只有应用自己的像素。

用法：
    python tools/capture_window.py <窗口标题关键字> <输出png>
"""
import ctypes
import ctypes.wintypes as wt
import sys

from PIL import Image

u = ctypes.windll.user32
g = ctypes.windll.gdi32

PW_RENDERFULLCONTENT = 0x00000002
SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class RECT(ctypes.Structure):
    _fields_ = [("L", ctypes.c_long), ("T", ctypes.c_long),
                ("R", ctypes.c_long), ("B", ctypes.c_long)]


def find_window(keyword):
    hits = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, _):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, buf, n + 1)
            if keyword in buf.value:
                r = RECT()
                u.GetWindowRect(h, ctypes.byref(r))
                hits.append((h, buf.value, r))
        return True

    u.EnumWindows(cb, 0)
    return hits


def capture(hwnd, w, h):
    hdc = u.GetWindowDC(hwnd)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    g.SelectObject(mdc, bmp)

    # 2 = PW_RENDERFULLCONTENT，DirectComposition/WebView2 必须带这个标志
    ok = u.PrintWindow(hwnd, mdc, PW_RENDERFULLCONTENT)
    if not ok:
        u.PrintWindow(hwnd, mdc, 0)

    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = w
    bi.bmiHeader.biHeight = -h  # 负数 = 自上而下，省一次翻转
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0

    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), DIB_RGB_COLORS)

    g.DeleteObject(bmp)
    g.DeleteDC(mdc)
    u.ReleaseDC(hwnd, hdc)
    return Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")


def main():
    if len(sys.argv) < 3:
        print("usage: capture_window.py <title-keyword> <out.png>")
        return 2
    keyword, out = sys.argv[1], sys.argv[2]
    hits = find_window(keyword)
    if not hits:
        print("窗口未找到:", keyword)
        return 1
    hwnd, title, r = hits[0]
    w, h = r.R - r.L, r.B - r.T
    print("hwnd=%s title=%r size=%dx%d" % (hwnd, title, w, h))
    img = capture(hwnd, w, h)
    img.save(out)
    # 全黑说明抓取失败（WebView2 未就绪）
    ex = img.convert("L").getextrema()
    print("saved:", out, "size=%dx%d" % img.size, "亮度范围:", ex,
          "→", "OK" if ex[1] > 40 else "疑似全黑")
    return 0


if __name__ == "__main__":
    sys.exit(main())
