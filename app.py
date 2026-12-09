# -*- coding: utf-8 -*-
"""POJIA Studio —— 破甲工作台启动器。

结构：本地 WSGI 服务（127.0.0.1 随机端口）+ pywebview(WebView2) 承载前端。
这样界面可以纯 HTML/CSS 写，引擎仍是独立的 Python 子进程，互不污染。
"""
import os
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import config, server  # noqa: E402

WIN_TITLE = "小洋破甲 · XiaoYang PoJia"


class Bridge:
    """暴露给前端 JS 的窗口控制方法（无边框窗口需要自绘标题栏）。

    注意：窗口对象必须挂在带下划线的属性上。pywebview 会把 js_api 实例的
    所有公开属性递归展开成 JS 代理，一旦它看到 window 句柄就会顺着
    window.native.AccessibilityObject... 一路递归下去，最后窗口根本创建不出来。
    """

    def __init__(self):
        self._window = None

    def attach(self, win):
        self._window = win

    def minimize(self):
        if self._window:
            self._window.minimize()
        return True

    def set_compact(self, on):
        """登录页缩小/还原：缩成右下角 340x72 的胶囊，还原时回到原位原尺寸。

        几何记忆放在实例上；pywebview 的宽高走物理像素，按 DPI 折算。
        """
        w = self._window
        if not w:
            return False
        try:
            if on:
                self._full_geo = None
                try:
                    self._full_geo = (w.x, w.y, w.width, w.height)
                except Exception:
                    pass
                scale = _dpi_scale()
                mw, mh = int(340 * scale), int(72 * scale)
                try:
                    import ctypes
                    user32 = ctypes.windll.user32
                    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
                    x, y = sw - mw - 20, sh - mh - 52  # 右下角，任务栏上方
                except Exception:
                    x, y = 1200, 800
                try:
                    w.resize(mw, mh)
                    w.move(x, y)
                except Exception:
                    pass
            else:
                g = getattr(self, "_full_geo", None)
                if g:
                    try:
                        w.resize(g[2], g[3])
                        w.move(g[0], g[1])
                    except Exception:
                        pass
        except Exception:
            return False
        return True

    def maximize(self):
        w = self._window
        if not w:
            return False
        try:
            if w.state == 1:  # 1 = 最大化
                w.restore()
            else:
                w.maximize()
        except Exception:
            try:
                w.toggle_fullscreen()
            except Exception:
                pass
        return True

    def close(self):
        if self._window:
            self._window.destroy()
        return True

    def open_dir(self, path):
        """在资源管理器里打开目录（日志、配置所在处）。"""
        if path and os.path.exists(path):
            if os.path.isdir(path):
                os.startfile(path)  # noqa: S606 —— 本地目录打开
            else:
                os.startfile(os.path.dirname(path))
            return True
        return False


def _dpi_scale() -> float:
    """按系统 DPI 放大窗口尺寸。

    pywebview 的 width/height 走物理像素，150% 缩放下不补偿会让界面缩成一小块。
    这里显式声明 per-monitor DPI 感知，再按 dpi/96 折算，保证 CSS 视口宽度稳定。
    """
    if os.name != "nt":
        return 1.0
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
        dpi = ctypes.windll.user32.GetDpiForSystem()
        return max(1.0, dpi / 96.0)
    except Exception:
        return 1.0


def _screen_size():
    if os.name != "nt":
        return (1920, 1080)
    try:
        import ctypes
        u = ctypes.windll.user32
        return (u.GetSystemMetrics(0), u.GetSystemMetrics(1))
    except Exception:
        return (1920, 1080)



def _force_show(title, width, height):
    """兜住 pywebview 的窗口放置问题。

    frameless 窗口在这套 WebView2 上偶尔被创建到 (-25600,-25600) 且处于最小化，
    界面上完全看不到。这里直接走 Win32：恢复 → 按工作区居中 → 置前，
    不碰 pywebview 的窗口代理，避免它自己的 COM 单线程检查。
    """
    if os.name != "nt":
        return False
    import ctypes
    import ctypes.wintypes as wt

    u = ctypes.windll.user32

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    for _ in range(80):  # 最多等 20s：首次建 WebView2 环境会慢
        time.sleep(0.25)
        hwnd = u.FindWindowW(None, title)
        if not hwnd:
            continue
        r = RECT()
        u.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
        wa_w, wa_h = r.right - r.left, r.bottom - r.top
        w = min(int(width), int(wa_w * 0.92))
        h = min(int(height), int(wa_h * 0.92))
        x = r.left + max(0, (wa_w - w) // 2)
        y = r.top + max(0, (wa_h - h) // 2)
        u.ShowWindow(hwnd, 9)                                  # SW_RESTORE
        u.SetWindowPos(hwnd, 0, x, y, w, h, 0x0040)            # SWP_SHOWWINDOW
        u.SetForegroundWindow(hwnd)
        print("[POJIA] window placed at %d,%d %dx%d" % (x, y, w, h), flush=True)
        return True
    print("[POJIA] 没找到窗口句柄，界面可能没创建成功", flush=True)
    return False


def main():
    cfg = config.load()
    httpd, port = server.make_server()
    page = (os.environ.get("POJIA_PAGE") or "").strip()
    url = "http://127.0.0.1:%d/%s" % (port, ("#" + page) if page else "")
    bridge = Bridge()

    try:
        import webview
    except Exception as e:
        print("pywebview 不可用：%s" % e)
        print("界面地址：%s" % url)
        input("按回车退出…")
        return 1

    scale = _dpi_scale()
    sw, sh = _screen_size()
    # pywebview 的 width/height 是逻辑像素，系统会按 DPI 再放大；
    # 所以这里用逻辑可用宽高做上限，避免窗口物理尺寸超出屏幕。
    lw, lh = sw / scale, sh / scale
    win_w = int(min(1300, lw * 0.88))
    win_h = int(min(820, lh * 0.86))
    print("[POJIA] dpi=%.2f screen=%dx%d logical=%.0fx%.0f window=%dx%d"
          % (scale, sw, sh, lw, lh, win_w, win_h), flush=True)

    def picker(mode, title):
        """用 pywebview 的原生对话框；没有窗口对象时返回空，让前端退回手填。"""
        if not webview.windows:
            return ""
        w = webview.windows[0]
        kind = webview.OPEN_DIALOG if mode == "file" else webview.FOLDER_DIALOG
        res = w.create_file_dialog(kind, allow_multiple=False, directory="")
        if not res:
            return ""
        return res[0] if isinstance(res, (list, tuple)) else str(res)

    server.set_picker(picker)

    threading.Thread(target=_force_show, args=(WIN_TITLE, win_w, win_h),
                     daemon=True).start()

    win = webview.create_window(
        WIN_TITLE,
        url,
        width=win_w,
        height=win_h,
        # 下限给到"胶囊尺寸"：登录页可缩到 340x72 的迷你条（set_compact），
        # 若下限仍是 1120x700 系统会把缩小的请求钳回原尺寸，功能等于失效。
        min_size=(int(340 * scale), int(72 * scale)),
        frameless=True,
        easy_drag=False,
        background_color="#080a10",
        text_select=True,
        js_api=bridge,
    )
    bridge.attach(win)

    # 不要在 start 的回调线程里碰窗口属性：pywebview 的 native 代理会触发
    # WebView2 的 COM 单线程检查，轻则刷错误日志，重则窗口渲染不出来。
    try:
        webview.start(debug=bool(os.environ.get("POJIA_DEBUG")), private_mode=True,
                      storage_path=os.path.join(config.app_dir(), "logs", "webview"),
                      gui="edgechromium")
    finally:
        try:
            httpd.shutdown()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        input("启动失败，按回车退出…")
        sys.exit(1)
