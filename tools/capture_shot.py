# -*- coding: utf-8 -*-
"""给 README 取界面截图（最大化 + 全屏物理抓取 + 自动裁边）。

坐标坑记录：
    GetWindowRect / GetClientRect 在 125% 缩放下返回的是**逻辑像素**，
    而 PIL.ImageGrab 用的是**物理像素**。按逻辑尺寸去 grab，等于只抓了
    1/1.25 = 80% 的画面，右侧一列会被切掉 —— 看起来像布局溢出，其实是抓错范围。
    所以这里不按窗口矩形抓，改为整体抓全屏（物理），再按暗像素占比裁出应用区域。

用法：
    python tools/capture_shot.py <窗口标题关键字> <输出png>
"""
import ctypes
import ctypes.wintypes as wt
import sys
import time

from PIL import ImageGrab

u = ctypes.windll.user32
SW_MAXIMIZE = 3
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_SHOWWINDOW = 0x0001, 0x0002, 0x0040


def find_window(keyword):
    hits = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, _):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, buf, n + 1)
            if keyword in buf.value:
                hits.append(h)
        return True

    u.EnumWindows(cb, 0)
    return hits


def trim(img):
    """裁掉应用窗口之外的一切（桌面、任务栏、别的窗口）。

    应用是深色主题，其余区域基本是浅色；按行列的暗像素占比取边界。
    """
    W, H = img.size
    px = img.load()

    def dark(x, y):
        r, g, b = px[x, y][:3]
        return max(r, g, b) < 72

    def row_score(y):
        xs = range(0, W, 6)
        return sum(1 for x in xs if dark(x, y)) / len(xs)

    def col_score(x):
        ys = range(0, H, 6)
        return sum(1 for y in ys if dark(x, y)) / len(ys)

    top = next((y for y in range(H) if row_score(y) > 0.55), 0)
    bottom = next((y for y in range(H - 1, -1, -1) if row_score(y) > 0.55), H - 1)
    left = next((x for x in range(W) if col_score(x) > 0.55), 0)
    right = next((x for x in range(W - 1, -1, -1) if col_score(x) > 0.55), W - 1)
    return img.crop((left, top, right + 1, bottom + 1))


def main():
    if len(sys.argv) < 3:
        print("usage: capture_shot.py <title-keyword> <out.png>")
        return 2
    keyword, out = sys.argv[1], sys.argv[2]

    hits = find_window(keyword)
    if not hits:
        print("窗口未找到:", keyword)
        return 1
    hwnd = hits[0]

    u.ShowWindow(hwnd, SW_MAXIMIZE)
    u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                   SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    u.SetForegroundWindow(hwnd)
    u.BringWindowToTop(hwnd)
    time.sleep(2.0)

    shot = ImageGrab.grab(all_screens=True)
    print("全屏物理尺寸:", shot.size)
    img = trim(shot)
    img.save(out)
    print("saved:", out, "size=%dx%d" % img.size,
          "亮度:", img.convert("L").getextrema())
    return 0


if __name__ == "__main__":
    sys.exit(main())
