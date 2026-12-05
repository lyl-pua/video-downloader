# 视频下载器

基于 Python + tkinter + yt-dlp 的 Windows 桌面视频下载工具。粘贴链接、选择画质即可下载，支持最高 4K/8K、多链接并行、播放列表/分P 批量下载。

[**下载 Windows 安装包**](https://github.com/lyl-pua/video-downloader/releases/latest)

## 功能

- **最高 4K/8K**：自动选择站点最高画质，音视频合并为 MP4
- **多链接并行**：一次粘贴多个链接，1-6 个任务同时下载
- **播放列表 / 分P**：自动识别播放列表，可选择下载范围；支持整季续下
- **多平台**：B 站、YouTube 及所有 yt-dlp 支持的平台
- **Cookie / 代理**：支持 Edge / Chrome / Firefox 登录信息或 cookies.txt，适配需要登录或代理的网络环境
- **任务面板**：每个任务独立进度、速度、剩余时间与日志
- **纯本地**：下载文件直接保存到本机，不上传任何数据

## 直接使用

运行安装包 `VideoDownloader_Setup_v2.0.0.exe`，按向导安装后双击桌面快捷方式。

默认保存目录：`F:\video`（可在界面中修改）。

## 源码运行

```bash
python -m pip install -U yt-dlp
python video_downloader.pyw
```

或双击 `启动.bat`（优先使用 `pythonw`，不显示命令行窗口）。

## 备选：WebView 版

`app_web.pyw` + `ui/index.html` 是 WebView 界面版本（需额外安装 `pywebview`），与主程序共用 yt-dlp 下载能力。主安装包使用的是更轻量的 tkinter 版本 `video_downloader.pyw`。

```bash
pip install yt-dlp pywebview
python app_web.pyw
```

## 打包

```bash
pip install pyinstaller
pyinstaller --noconfirm --clean VideoDownloader.spec
```

然后用 Inno Setup 6 编译安装包：

```bash
ISCC.exe installer\VideoDownloader.iss
```

产物：

- `dist\VideoDownloader\`：免安装目录
- `installer\VideoDownloader_Setup_v2.0.0.exe`：安装包

## 项目结构

```
视频下载器/
├── video_downloader.pyw      # 主程序（tkinter GUI + yt-dlp）
├── app_web.pyw               # 备选 WebView 版后端
├── ui/index.html             # 备选 WebView 版界面
├── 启动.bat                  # 源码版启动入口
├── requirements.txt
├── VideoDownloader.spec      # PyInstaller 打包配置
├── installer/
│   └── VideoDownloader.iss   # Inno Setup 安装脚本
├── assets/
│   ├── VideoDownloader.ico   # 应用图标
│   └── screenshot.png        # 界面截图
└── docs/
    └── ui-design.html        # 高保真 UI 设计规范
```

## 说明

- 下载 4K/8K 视频需要站点本身提供该清晰度，文件体积较大，请预留磁盘空间。
- YouTube 出现人机验证时，可在界面选择浏览器登录信息，或导入 cookies.txt。
- 本工具仅用于下载你有权访问的内容，请遵守各平台服务条款与版权规定。

## License

[MIT](LICENSE)
