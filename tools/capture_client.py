# -*- coding: utf-8 -*-
"""把窗口摆到固定位置并只截客户区，用于 README 截图。

为什么不用 PrintWindow：WebView2 走 DirectComposition，PrintWindow 拿到的是
空位图（全黑）。改用「移动到确定坐标 + 置顶 + 按 GetClientRect/ClientToScreen
算出的客户区矩形取屏」，这样裁出来的像素里只有 WebView 内容，不会带桌面。

用法：
    python tools/capture_client.py <窗口标题关键字> <输出png> [x y]
"""
import ctypes
import ctypes.wintypes as wt
import sys
import time

from PIL import ImageGrab

u = ctypes.windll.user32


class RECT(ctypes.Structure):
    _fields_ = [("L", ctypes.c_long), ("T", ctypes.c_long),
                ("R", ctypes.c_long), ("B", ctypes.c_long)]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def find_window(keyword):
    hits = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, _):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, buf, n + 1)
            if keyword in buf.value:
                hits.append((h, buf.value))
        return True

    u.EnumWindows(cb, 0)
    return hits


def main():
    if len(sys.argv) < 3:
        print("usage: capture_client.py <title-keyword> <out.png> [x y]")
        return 2
    keyword, out = sys.argv[1], sys.argv[2]
    px = int(sys.argv[3]) if len(sys.argv) > 3 else 120
    py = int(sys.argv[4]) if len(sys.argv) > 4 else 80
    win_w = int(sys.argv[5]) if len(sys.argv) > 5 else 1400
    win_h = int(sys.argv[6]) if len(sys.argv) > 6 else 815

    hits = find_window(keyword)
    if not hits:
        print("窗口未找到:", keyword)
        return 1
    hwnd, title = hits[0]

    u.ShowWindow(hwnd, 9)  # SW_RESTORE
    if win_w > 0 and win_h > 0:
        # 注意：MoveWindow 之后 WebView2 的 CSS 视口会被 DPI 算出比客户区更宽的宽度
        # （125% 缩放下 1553 物理客户区对应 1286 CSS 视口 = 1607 物理），
        # 结果右边一列被物理裁掉。截图时应保持应用自己的默认尺寸，不要手动 resize。
        u.SetWindowPos(hwnd, -1, px, py, win_w, win_h, 0x0040)
    u.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
    u.SetForegroundWindow(hwnd)
    u.BringWindowToTop(hwnd)
    time.sleep(1.5)

    cr = RECT()
    u.GetClientRect(hwnd, ctypes.byref(cr))
    origin = POINT(cr.L, cr.T)
    u.ClientToScreen(hwnd, ctypes.byref(origin))
    w, h = cr.R - cr.L, cr.B - cr.T
    print("client origin=(%d,%d) size=%dx%d" % (origin.x, origin.y, w, h))

    img = ImageGrab.grab(bbox=(origin.x, origin.y, origin.x + w, origin.y + h), all_screens=True)
    img = autocrop(img)
    img.save(out)
    ex = img.convert("L").getextrema()
    print("saved:", out, "size=%dx%d" % img.size, "亮度范围:", ex,
          "→", "OK" if ex[1] > 120 else "疑似异常")
    return 0


def autocrop(img):
    """裁掉四周混进来的其它窗口像素。

    应用界面是深色主题、其它窗口是浅色，所以按「暗像素占比」找边界。
    frameless 窗口在 DPI 缩放下并不保证客户区原点等于窗口原点，
    实测 1.25 倍下左右上各有 16~31px 的偏移会露出背后的桌面。
    """
    W, H = img.size
    px = img.load()

    def dark(x, y):
        r, g, b = px[x, y]
        return max(r, g, b) < 70

    def row_dark(y):
        xs = range(0, W, 4)
        return sum(1 for x in xs if dark(x, y)) / len(xs)

    def col_dark(x):
        ys = range(0, H, 4)
        return sum(1 for y in ys if dark(x, y)) / len(ys)

    top = next((y for y in range(H) if row_dark(y) > 0.6), 0)
    left = next((x for x in range(W) if col_dark(x) > 0.6), 0)
    bottom = next((y for y in range(H - 1, -1, -1) if row_dark(y) > 0.6), H - 1)
    right = next((x for x in range(W - 1, -1, -1) if col_dark(x) > 0.6), W - 1)
    box = (left, top, right + 1, bottom + 1)
    print("autocrop box=%s" % (box,))
    return img.crop(box)


if __name__ == "__main__":
    sys.exit(main())
