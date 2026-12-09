# 小洋破甲 · Studio

小洋破甲 桌面控制台 —— Python 后端 + 原生 Web 前端 + pywebview(WebView2) 承载的三端应用。
用于检测 / 注入 / 还原 15 个 AI 客户端的内置人格，附带渗透测试、逆向工坊、编解码、侦察、桌面接管等工具页。

![总览](docs/screenshot.png)

登录页（右上角「─」可把窗口缩成右下角胶囊，点胶囊还原）：

![登录](docs/login.png)

## 架构

```
app.py            pywebview 外壳：DPI 补偿、frameless 窗口放置、js_api 桥（Bridge）
build.py          PyInstaller 打包 + 随包 Python 运行时部署 + zip 分发
core/server.py    Bottle WSGI 服务（127.0.0.1 随机端口，每个请求校验 X-Token）
core/engine.py    引擎子进程调用封装（超时、编码、--wb-install 自动补参）
core/config.py    路径 / 版本 / WorkBuddy 安装检测（detect_wb_install）
core/scanner.py   15 个破甲目标的扫描与状态汇总
web/              前端（原生 HTML/CSS/JS，无框架、无构建步骤）
tools/            Blender 资产生成器、截图工具
```

引擎本体（`破甲一键通.py`，v9.0）源码见公开仓库 https://github.com/xiyue870/pojia-next ，
已随本仓库 `engine/` 目录镜像一份，方便直接查阅。

## 下载与安装（公开）

- **现成安装包**：https://github.com/xiyue870/xiaoyang-pojia-studio/releases/tag/v2.4.0
  → 直接点 `xiaoyang-pojia-v2.4.0.zip`（47 MB，含随包 Python 运行时，解压双击 `小洋破甲.exe` 即可）。
- **引擎源码**：https://github.com/xiyue870/pojia-next
- **从源码运行**：按下方「本地运行」，需 Python 3.9+。

## 本地运行

```bash
pip install bottle pywebview pillow requests pefile capstone
python app.py
```

打包：

```bash
python build.py          # onedir，产物 dist/小洋破甲-v<版本>.zip
```

## 本版更新（v2.4.0）

- **引擎 9.0**：`list_processes()` 加 20 秒 TTL 缓存，`status` 从 26.4s → 2.6s；杀进程前主动失效缓存防误判
- **Blender 三维 UI**：无头渲染出晶核 / 八面体两套透明 PNG，品牌徽标呼吸、总览页全息核心自转、卡片鼠标跟随 3D 倾斜
- **登录页可缩小**：右上角「─」缩成右下角 340×72 胶囊，点击还原；`set_compact` 记住原几何，登录成功自动还原
- 构建脚本清扫运行残留（`logs/`、`__pycache__`、`*.pyc`），zip 不再混入缓存文件

## 许可

MIT。完全免费，官方仓库 https://github.com/z91772524-ai/pojia-next ，QQ 交流群 1121243020 。
