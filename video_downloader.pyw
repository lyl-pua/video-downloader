# -*- coding: utf-8 -*-
"""视频下载器：yt-dlp 的图形界面。

双击桌面快捷方式或本目录下的「启动.bat」即可使用。
默认把文件保存到 F:\\video。支持自动识别播放列表 / 分P 并选择下载范围，
支持多链接并行下载与最高 4K 画质。
"""
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk

try:
    import yt_dlp
    from yt_dlp.utils import DownloadError
except Exception as exc:  # pragma: no cover
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror("视频下载器", "缺少 yt-dlp，请先在命令行执行：\n\npython -m pip install -U yt-dlp\n\n错误：%s" % exc)
    sys.exit(1)


APP_TITLE = "视频下载器"
DEFAULT_DIR = r"F:\video"
DEFAULT_COOKIE_DIR = r"F:\video\cookies"

# 配色方案（与高保真设计稿 v2.0 令牌一致）
C = {
    "bg":         "#F7F8FA",   # 浅色背景
    "card":       "#FFFFFF",   # 卡片
    "primary":    "#5B6CFF",   # 主色 靛蓝
    "primary_dk": "#4A5BEA",   # 主色 按下
    "primary_lt": "#EEF0FF",   # 主色 12% 软底
    "text":       "#171A21",   # 主文字
    "sub":        "#5A6172",   # 次文字
    "sub2":       "#9AA1B2",   # 辅文字
    "border":     "#EBECEF",   # 描边 rgba(23,26,33,.08)
    "ok":         "#1FA38D",   # 成功 青绿深
    "fail":       "#E4574A",   # 失败 珊瑚深
    "warn":       "#E4574A",   # 警告 珊瑚深
    "trough":     "#ECEEF2",   # 进度槽
    "log_bg":     "#FBFCFE",   # 日志底
}

QUALITIES = {
    "最高画质（含 4K/8K）": "best",
    "4K 及以下（2160p）":  "2160",
    "2K 及以下（1440p）":  "1440",
    "1080p 及以下":       "1080",
    "720p 及以下":        "720",
    "480p 及以下":        "480",
    "仅音频（MP3）":       "mp3",
}
QUALITY_HINTS = {
    "best": "自动选站点最高清晰度（可达 4K/8K），合并为 MP4",
    "2160": "4K 超清，需站点提供该清晰度，文件较大",
    "1440": "2K 高清，画质与体积平衡",
    "1080": "全高清，日常推荐",
    "720":  "高清，体积较小",
    "480":  "标清，省空间",
    "mp3":  "只提取音频并转为 MP3",
}
COOKIES = {
    "不需要":            None,
    "使用 Edge 登录信息":  "edge",
    "使用 Chrome 登录信息": "chrome",
    "使用 Firefox 登录信息": "firefox",
    "使用 cookies.txt 文件": "file",
}
BROWSER_PROCESS = {"edge": "msedge.exe", "chrome": "chrome.exe", "firefox": "firefox.exe"}
BROWSER_LABEL = {"edge": "Edge", "chrome": "Chrome", "firefox": "Firefox"}
CONCURRENCY = ["1", "2", "4", "8", "16"]
SIM_TASKS = ["1", "2", "3", "4", "6"]


class Cancelled(Exception):
    pass


# ------------------------------------------------------------ helpers
def human_size(n):
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%.1f %s" % (n, unit)
        n /= 1024
    return "%.1f TB" % n


def human_eta(sec):
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return ""
    if sec < 0:
        return ""
    if sec >= 3600:
        return "%d时%02d分" % (sec // 3600, sec % 3600 // 60)
    if sec >= 60:
        return "%d分%02d秒" % (sec // 60, sec % 60)
    return "%d秒" % sec


def human_speed(bps):
    if not bps:
        return "-"
    return human_size(bps) + "/s"


# ------------------------------------------------------------ logger (yt-dlp -> queue)
class QueueLogger:
    def __init__(self, q):
        self.q = q

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        text = str(msg).strip()
        if text:
            self.q.put(("log", "提示：" + text))

    def error(self, msg):
        pass


# ============================================================ App
class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.worker = None
        self.cancel_event = threading.Event()
        self.running = False
        self.tasks = {}          # iid -> dict
        self._node_ok = bool(shutil.which("node"))
        self._remember_playlist = None  # 会话内记住的播放列表下载选择
        self._pl_lock = threading.Lock()  # 串行化播放列表范围选择弹窗

        root.title(APP_TITLE)
        root.geometry("960x800")
        root.minsize(860, 680)
        root.configure(bg=C["bg"])

        self.outdir = tk.StringVar(value=DEFAULT_DIR)
        self.quality = tk.StringVar(value=list(QUALITIES)[0])
        self.cookie = tk.StringVar(value=list(COOKIES)[0])
        self.cookie_file = tk.StringVar(value="")
        self.proxy = tk.StringVar(value=self._detect_proxy())
        self.playlist = tk.BooleanVar(value=False)
        self.use_node = tk.BooleanVar(value=self._node_ok)
        self.concurrency = tk.StringVar(value="4")
        self.sim_tasks = tk.StringVar(value="2")
        self.quality_hint = tk.StringVar(value=QUALITY_HINTS["best"])
        self.status = tk.StringVar(value="就绪")
        self.recog = tk.StringVar(value="")        # 识别结果提示
        self.total_pct = tk.StringVar(value="0%")
        self.speed_var = tk.StringVar(value="")
        self.size_var = tk.StringVar(value="")
        self.eta_var = tk.StringVar(value="")
        self.file_var = tk.StringVar(value="等待开始")

        self.quality.trace_add("write", self._update_quality_hint)

        Path(DEFAULT_COOKIE_DIR).mkdir(parents=True, exist_ok=True)
        self._build_ui()
        self._check_deps()
        self.root.after(120, self._poll)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # -------------------------------------------------------- UI build
    def _build_ui(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        root_family = "Microsoft YaHei UI"
        self.root.option_add("*Font", (root_family, 10))
        style.configure("TFrame", background=C["bg"])
        style.configure("Card.TFrame", background=C["card"])
        style.configure("TLabel", background=C["bg"], foreground=C["text"])
        style.configure("Card.TLabel", background=C["card"], foreground=C["text"])
        style.configure("Sub.TLabel", background=C["bg"], foreground=C["sub"], font=(root_family, 9))
        style.configure("CardSub.TLabel", background=C["card"], foreground=C["sub"], font=(root_family, 9))
        style.configure("TButton", padding=(12, 7))
        style.configure("Primary.TButton", padding=(14, 8))
        style.configure("TCombobox", padding=4)
        style.configure("TCheckbutton", background=C["card"], foreground=C["text"])
        style.configure("Horizontal.TProgressbar", troughcolor=C["trough"],
                        background=C["primary"], thickness=16, bordercolor=C["border"],
                        lightcolor=C["primary"], darkcolor=C["primary_dk"])
        # Treeview 样式
        style.configure("Treeview", rowheight=28, font=(root_family, 9),
                        background=C["card"], fieldbackground=C["card"], foreground=C["text"])
        style.configure("Treeview.Heading", font=(root_family, 9, "bold"),
                        background=C["bg"], foreground=C["text"])
        style.map("Treeview", background=[("selected", C["primary_lt"])],
                  foreground=[("selected", C["text"])])

        # ---------- Header ----------
        header = tk.Frame(self.root, bg=C["card"], height=74)
        header.pack(fill="x")
        header.pack_propagate(False)
        logo = tk.Label(header, text="⬇", bg=C["primary"], fg="#fff", width=3, height=1,
                        font=(root_family, 18, "bold"))
        logo.pack(side="left", padx=(22, 14), pady=16)
        tk.Label(header, text=APP_TITLE, bg=C["card"], fg=C["text"],
                 font=(root_family, 16, "bold")).pack(side="left", pady=(14, 0), anchor="n")
        tk.Label(header, text="粘贴链接 → 识别播放列表/分P → 选择画质 → 开始下载 · 支持多任务并行 / 4K",
                 bg=C["card"], fg=C["sub"], font=(root_family, 9)).pack(
            side="left", padx=(14, 0), pady=(20, 0), anchor="n")
        self.node_chip = tk.Label(header, text="", bg=C["card"], fg=C["sub"],
                                  font=(root_family, 9), padx=8)
        self.node_chip.pack(side="right", padx=(0, 22), pady=24)
        tk.Frame(self.root, bg=C["primary"], height=3).pack(fill="x")

        body = ttk.Frame(self.root, padding=(20, 14, 20, 14))
        body.pack(fill="both", expand=True)

        # ---------- 链接卡片 ----------
        card1 = ttk.Frame(body, style="Card.TFrame", padding=14)
        card1.pack(fill="x", pady=(0, 10))
        top = ttk.Frame(card1, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="🔗 视频链接（一行一个，可一次粘贴多个，多链接可并行下载）",
                  style="Card.TLabel", font=(root_family, 10, "bold")).pack(side="left")
        ttk.Button(top, text="🔍 识别链接", command=self._recognize_urls, width=12).pack(side="right")
        ttk.Button(top, text="清空", command=self._clear_urls, width=6).pack(side="right", padx=(0, 8))

        self.url_text = tk.Text(card1, height=4, wrap="word", relief="flat", bd=0,
                                highlightthickness=1, highlightbackground=C["border"],
                                highlightcolor=C["primary"], font=("Consolas", 10),
                                bg=C["card"], fg=C["text"], insertbackground=C["text"],
                                padx=10, pady=8)
        self.url_text.pack(fill="x", pady=(8, 6))
        ttk.Label(card1, textvariable=self.recog, style="CardSub.TLabel").pack(anchor="w")

        # ---------- 选项卡片 ----------
        card2 = ttk.Frame(body, style="Card.TFrame", padding=14)
        card2.pack(fill="x", pady=(0, 10))
        ttk.Label(card2, text="⚙ 下载设置", style="Card.TLabel",
                  font=(root_family, 10, "bold")).pack(anchor="w", pady=(0, 8))

        r1 = ttk.Frame(card2, style="Card.TFrame")
        r1.pack(fill="x", pady=(0, 8))
        ttk.Label(r1, text="画质", style="Card.TLabel").pack(side="left")
        ttk.Combobox(r1, textvariable=self.quality, values=list(QUALITIES),
                     state="readonly", width=18).pack(side="left", padx=(6, 8))
        ttk.Label(r1, textvariable=self.quality_hint, style="CardSub.TLabel").pack(side="left", padx=(0, 20))
        ttk.Label(r1, text="同时下载", style="Card.TLabel").pack(side="left")
        ttk.Combobox(r1, textvariable=self.sim_tasks, values=SIM_TASKS,
                     state="readonly", width=4).pack(side="left", padx=(6, 16))
        ttk.Label(r1, text="分片并发", style="Card.TLabel").pack(side="left")
        ttk.Combobox(r1, textvariable=self.concurrency, values=CONCURRENCY,
                     state="readonly", width=4).pack(side="left", padx=(6, 0))

        r2 = ttk.Frame(card2, style="Card.TFrame")
        r2.pack(fill="x", pady=(0, 8))
        ttk.Label(r2, text="登录", style="Card.TLabel").pack(side="left")
        ttk.Combobox(r2, textvariable=self.cookie, values=list(COOKIES),
                     state="readonly", width=20).pack(side="left", padx=(6, 8))
        ttk.Button(r2, text="选文件", command=self._choose_cookie_file, width=7).pack(side="left", padx=(0, 18))
        ttk.Checkbutton(r2, text="下载整个播放列表", variable=self.playlist).pack(side="left")
        ttk.Checkbutton(r2, text="YouTube 加速(node)", variable=self.use_node).pack(side="left", padx=(14, 0))

        r3 = ttk.Frame(card2, style="Card.TFrame")
        r3.pack(fill="x", pady=(0, 8))
        ttk.Label(r3, text="代理", style="Card.TLabel").pack(side="left")
        ttk.Entry(r3, textvariable=self.proxy).pack(side="left", fill="x", expand=True, padx=(6, 8))
        ttk.Label(r3, text="留空=不走代理；例 http://127.0.0.1:7897", style="CardSub.TLabel").pack(side="left")

        r4 = ttk.Frame(card2, style="Card.TFrame")
        r4.pack(fill="x")
        ttk.Label(r4, text="保存到", style="Card.TLabel").pack(side="left")
        ttk.Entry(r4, textvariable=self.outdir, state="readonly").pack(side="left", fill="x", expand=True, padx=(6, 8))
        ttk.Button(r4, text="更改", command=self._choose_dir, width=6).pack(side="left")
        ttk.Button(r4, text="打开文件夹", command=self._open_dir, width=10).pack(side="left", padx=(8, 0))

        # ---------- 操作行 ----------
        action = ttk.Frame(body, style="TFrame")
        action.pack(fill="x", pady=(0, 8))
        self.start_btn = tk.Button(action, text="▶ 开始下载", command=self._start,
                                   bg=C["primary"], fg="#fff", activebackground=C["primary_dk"],
                                   activeforeground="#fff", relief="flat", bd=0,
                                   font=(root_family, 10, "bold"), padx=24, pady=9,
                                   cursor="hand2", disabledforeground="#C3C9F5")
        self.start_btn.pack(side="left")
        self.cancel_btn = tk.Button(action, text="■ 取消", command=self._cancel,
                                    bg="#F2F4F8", fg=C["text"], activebackground="#E7EAF0",
                                    relief="flat", bd=0, padx=18, pady=9, state="disabled",
                                    font=(root_family, 10), cursor="hand2")
        self.cancel_btn.pack(side="left", padx=(10, 0))
        self.series_btn = tk.Button(action, text="📚 系列下载", command=self._choose_series,
                                    bg="#F2F4F8", fg=C["text"], activebackground="#E7EAF0",
                                    relief="flat", bd=0, padx=16, pady=9,
                                    font=(root_family, 10), cursor="hand2",
                                    disabledforeground=C["sub2"])
        self.series_btn.pack(side="left", padx=(10, 0))
        ttk.Label(action, textvariable=self.status, foreground=C["sub"]).pack(side="left", padx=(16, 0))

        # ---------- 总进度 ----------
        ttk.Label(body, text="📊 总进度（多任务时为汇总）", style="TLabel",
                  font=(root_family, 10, "bold")).pack(anchor="w", pady=(2, 4))
        prog_card = ttk.Frame(body, style="Card.TFrame", padding=14)
        prog_card.pack(fill="x", pady=(0, 10))
        ptop = ttk.Frame(prog_card, style="Card.TFrame")
        ptop.pack(fill="x")
        ttk.Label(ptop, textvariable=self.file_var, style="Card.TLabel",
                  font=(root_family, 10, "bold")).pack(side="left")
        ttk.Label(ptop, textvariable=self.total_pct, style="Card.TLabel",
                  font=(root_family, 11, "bold"), foreground=C["primary"]).pack(side="right")
        self.progress = ttk.Progressbar(prog_card, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(8, 8))
        stat = ttk.Frame(prog_card, style="Card.TFrame")
        stat.pack(fill="x")
        ttk.Label(stat, text="速度", style="CardSub.TLabel").pack(side="left")
        ttk.Label(stat, textvariable=self.speed_var, style="Card.TLabel",
                  font=(root_family, 10, "bold"), foreground=C["ok"]).pack(side="left", padx=(4, 18))
        ttk.Label(stat, text="已下载", style="CardSub.TLabel").pack(side="left")
        ttk.Label(stat, textvariable=self.size_var, style="Card.TLabel").pack(side="left", padx=(4, 18))
        ttk.Label(stat, text="剩余", style="CardSub.TLabel").pack(side="left")
        ttk.Label(stat, textvariable=self.eta_var, style="Card.TLabel").pack(side="left", padx=(4, 0))

        # ---------- 任务列表 ----------
        ttk.Label(body, text="📋 任务列表", style="TLabel", font=(root_family, 10, "bold")).pack(anchor="w", pady=(2, 4))
        list_frame = ttk.Frame(body, style="TFrame")
        list_frame.pack(fill="x", pady=(0, 10))
        cols = ("state", "name", "pct", "speed", "eta", "size")
        self.tree = ttk.Treeview(list_frame, columns=cols, show="headings", height=6)
        headers = {"state": "状态", "name": "文件 / 链接", "pct": "进度",
                   "speed": "速度", "eta": "剩余", "size": "大小"}
        widths = {"state": 86, "name": 360, "pct": 70, "speed": 100, "eta": 90, "size": 110}
        for c in cols:
            self.tree.heading(c, text=headers[c])
            self.tree.column(c, width=widths[c], anchor="w" if c == "name" else "center")
        self.tree.tag_configure("running", foreground=C["primary"])
        self.tree.tag_configure("done", foreground=C["ok"])
        self.tree.tag_configure("fail", foreground=C["fail"])
        self.tree.tag_configure("wait", foreground=C["sub"])
        sb = ttk.Scrollbar(list_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="x", expand=True)
        sb.pack(side="right", fill="y")

        # ---------- 日志 ----------
        ttk.Label(body, text="📝 运行日志", style="TLabel", font=(root_family, 10, "bold")).pack(anchor="w", pady=(2, 4))
        log_frame = ttk.Frame(body, style="TFrame")
        log_frame.pack(fill="both", expand=True)
        self.log = tk.Text(log_frame, wrap="word", state="disabled", relief="flat", bd=0,
                           highlightthickness=1, highlightbackground=C["border"],
                           highlightcolor=C["border"],
                           bg=C["log_bg"], fg=C["sub"], font=(root_family, 9), padx=10, pady=8)
        lsb = ttk.Scrollbar(log_frame, command=self.log.yview)
        self.log.configure(yscrollcommand=lsb.set)
        self.log.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")

    # -------------------------------------------------------- deps / detect
    def _detect_proxy(self):
        common = [("http", 7897), ("http", 7890), ("http", 7891),
                  ("socks5", 7898), ("socks5", 7899),
                  ("http", 10809), ("socks5", 10808), ("socks5", 1080)]
        for proto, port in common:
            try:
                import socket as _s
                s = _s.socket(_s.AF_INET, _s.SOCK_STREAM)
                s.settimeout(0.4)
                ok = s.connect_ex(("127.0.0.1", port)) == 0
                s.close()
                if ok:
                    return "%s://127.0.0.1:%d" % (proto, port)
            except Exception:
                continue
        return ""

    def _check_deps(self):
        try:
            ver = yt_dlp.version.__version__
        except Exception:
            ver = "未知"
        ffmpeg = shutil.which("ffmpeg")
        self._log("yt-dlp %s 已就绪。" % ver)
        if ffmpeg:
            self._log("ffmpeg 已就绪，可自动合并高清视频和音频。")
        else:
            self._log("未找到 ffmpeg：高清合并和 MP3 转换可能不可用。")
        if self._node_ok:
            self._log("检测到 Node.js，已默认启用 YouTube 加速（node + 远程 n 求解）。")
            self.node_chip.configure(text="● node 就绪", fg=C["ok"])
        else:
            self._log("未检测到 Node.js：YouTube 下载可能遇到 bot 验证，建议安装 Node.js。")
            self.node_chip.configure(text="● 未检测到 node", fg=C["warn"])
        cookie_dir = Path(DEFAULT_COOKIE_DIR)
        if cookie_dir.exists():
            found = list(cookie_dir.glob("*.txt"))
            if found:
                self._log("检测到预置 cookies 文件：%s（点「选文件」可直接选）" %
                          ", ".join(f.name for f in found))
        self._log("把链接粘贴到上方，可点「识别链接」判断是否为播放列表/分P，再点「开始下载」。")
        self._log("支持多链接并行下载（「同时下载」）与 4K 画质；4K 文件较大，请确保磁盘空间充足。")
        self._log("已有清单可点「📚 系列下载」选择 CSV（如 F:\\video\\零基础学英语\\episodes.csv）按集续下。")

    # -------------------------------------------------------- actions
    def _choose_dir(self):
        path = filedialog.askdirectory(initialdir=self.outdir.get() or DEFAULT_DIR)
        if path:
            self.outdir.set(os.path.normpath(path))

    def _choose_cookie_file(self):
        path = filedialog.askopenfilename(
            title="选择 cookies.txt", initialdir=DEFAULT_COOKIE_DIR,
            filetypes=[("Cookies 文本", "*.txt"), ("所有文件", "*.*")])
        if path:
            self.cookie_file.set(path)
            self.cookie.set("使用 cookies.txt 文件")
            self._log("已选择 cookies 文件：%s" % path)

    def _update_quality_hint(self, *_):
        q = QUALITIES.get(self.quality.get(), "best")
        self.quality_hint.set(QUALITY_HINTS.get(q, ""))

    def _browser_running(self, name):
        exe = BROWSER_PROCESS.get(name)
        if not exe:
            return False
        try:
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq %s" % exe],
                capture_output=True, timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return exe.lower().encode() in (out.stdout or b"").lower()
        except Exception:
            return False

    def _open_dir(self):
        path = self.outdir.get() or DEFAULT_DIR
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
            os.startfile(path)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, "打不开文件夹：%s" % exc)

    def _clear_urls(self):
        self.url_text.delete("1.0", "end")
        self.recog.set("")

    def _urls(self):
        raw = self.url_text.get("1.0", "end")
        urls = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            if not re.match(r"^https?://", line, re.I):
                raise ValueError("这一行不是有效链接：%s" % line)
            urls.append(line)
        return urls

    # -------------------------------------------------------- 识别播放列表
    def _recognize_urls(self):
        try:
            urls = self._urls()
        except ValueError as exc:
            messagebox.showwarning(APP_TITLE, str(exc))
            return
        if not urls:
            messagebox.showwarning(APP_TITLE, "先把链接粘贴到输入框。")
            return
        self.recog.set("正在识别…")
        threading.Thread(target=self._recognize_worker, args=(urls,), daemon=True).start()

    def _recognize_worker(self, urls):
        results = []
        for url in urls:
            results.append(self._probe_url(url))
        self.q.put(("recog", results))

    def _probe_url(self, url):
        try:
            opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noprogress": True}
            proxy = self.proxy.get().strip()
            if proxy:
                opts["proxy"] = proxy
            if self.use_node.get() and self._node_ok:
                opts["js_runtimes"] = {"node": {}}
                opts["remote_components"] = ["ejs:github"]
            browser = COOKIES.get(self.cookie.get())
            if browser == "file":
                p = self.cookie_file.get().strip()
                if p:
                    opts["cookiefile"] = p
            elif browser:
                opts["cookiesfrombrowser"] = (browser,)
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False, process=False)
            is_pl = info.get("_type") == "playlist" or "entries" in info
            title = (info.get("title") or info.get("playlist_title") or url or "").strip()
            count = None
            if is_pl:
                entries = info.get("entries")
                if entries is not None:
                    try:
                        count = len(list(entries))
                    except Exception:
                        count = None
            return {"url": url, "is_playlist": bool(is_pl), "title": title,
                    "count": count, "error": None}
        except Exception as e:
            return {"url": url, "is_playlist": False, "title": url,
                    "count": None, "error": str(e).strip() or e.__class__.__name__}

    def _show_recog(self, results):
        lines = []
        any_pl = False
        for r in results:
            if r["error"]:
                lines.append("• %s → 识别失败：%s" % (r["url"], r["error"]))
            elif r["is_playlist"]:
                any_pl = True
                cnt = ("约 %d 个" % r["count"]) if r["count"] else "多个"
                lines.append("• %s → 📋 播放列表/分P（%s）：%s" % (r["url"], cnt, r["title"]))
            else:
                lines.append("• %s → 🎬 单个视频：%s" % (r["url"], r["title"]))
        self.recog.set("\n".join(lines))
        if any_pl:
            self.playlist.set(True)
            self._log("识别到播放列表，已自动勾选「下载整个播放列表」。开始时可选择下载范围。")

    # -------------------------------------------------------- 播放列表下载范围选择
    def _ask_playlist_range(self, pl_urls):
        """检测到播放列表时弹框，让用户选择下载范围。返回 dict 或 None(取消)。"""
        if self._remember_playlist is not None:
            return self._remember_playlist
        dlg = tk.Toplevel(self.root)
        dlg.title("检测到播放列表 / 分P")
        dlg.configure(bg=C["card"])
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.resizable(False, False)
        result = {"mode": "cancel", "start": 1, "end": None, "remember": False}

        pad = {"padx": 18, "pady": 6}
        tk.Label(dlg, text="检测到 %d 个播放列表/分P 链接：" % len(pl_urls),
                 bg=C["card"], fg=C["text"], font=("Microsoft YaHei UI", 11, "bold")).pack(
            anchor="w", padx=18, pady=(16, 4))
        for u in pl_urls[:6]:
            tk.Label(dlg, text="  • " + u, bg=C["card"], fg=C["sub"],
                     font=("Consolas", 9), anchor="w").pack(fill="x", padx=18)
        if len(pl_urls) > 6:
            tk.Label(dlg, text="  ……等共 %d 个" % len(pl_urls),
                     bg=C["card"], fg=C["sub"], font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=18)

        tk.Label(dlg, text="请选择下载范围（应用到所有播放列表）：",
                 bg=C["card"], fg=C["text"], font=("Microsoft YaHei UI", 10, "bold")).pack(
            anchor="w", padx=18, pady=(14, 4))

        mode = tk.StringVar(value="all")
        tk.Radiobutton(dlg, text="仅下载当前视频（每个链接只下 1 个）", variable=mode, value="single",
                       bg=C["card"], fg=C["text"], anchor="w").pack(fill="x", **pad)
        tk.Radiobutton(dlg, text="下载全部 P（整个播放列表）", variable=mode, value="all",
                       bg=C["card"], fg=C["text"], anchor="w").pack(fill="x", **pad)
        range_row = tk.Frame(dlg, bg=C["card"])
        range_row.pack(fill="x", padx=18, pady=6)
        tk.Radiobutton(range_row, text="自定义：从 P", variable=mode, value="range",
                       bg=C["card"], fg=C["text"]).pack(side="left")
        start_e = tk.Entry(range_row, width=6)
        start_e.insert(0, "1")
        start_e.pack(side="left", padx=(4, 4))
        tk.Label(range_row, text="到 P", bg=C["card"], fg=C["text"]).pack(side="left")
        end_e = tk.Entry(range_row, width=6)
        end_e.insert(0, "")
        end_e.pack(side="left", padx=(4, 0))
        tk.Label(range_row, text="（留空=到最后）", bg=C["card"], fg=C["sub"],
                 font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(8, 0))

        remember = tk.BooleanVar(value=False)
        tk.Checkbutton(dlg, text="本次会话记住此选择，不再询问", variable=remember,
                       bg=C["card"], fg=C["text"]).pack(anchor="w", padx=18, pady=(8, 4))

        def on_ok():
            try:
                s = int(start_e.get().strip() or "1")
            except ValueError:
                s = 1
            e = end_e.get().strip()
            try:
                e = int(e) if e else None
            except ValueError:
                e = None
            result.update(mode=mode.get(), start=max(1, s), end=e, remember=remember.get())
            dlg.destroy()

        def on_cancel():
            result["mode"] = "cancel"
            dlg.destroy()

        btns = tk.Frame(dlg, bg=C["card"])
        btns.pack(fill="x", padx=18, pady=(12, 16))
        tk.Button(btns, text="确定", command=on_ok, bg=C["primary"], fg="#fff",
                  relief="flat", padx=22, pady=6, font=("Microsoft YaHei UI", 10, "bold"),
                  cursor="hand2").pack(side="right")
        tk.Button(btns, text="取消", command=on_cancel, bg=C["card"], fg=C["text"],
                  relief="solid", bd=1, padx=18, pady=6, cursor="hand2").pack(side="right", padx=(0, 10))
        dlg.protocol("WM_DELETE_WINDOW", on_cancel)
        self.root.wait_window(dlg)
        if result["mode"] == "cancel":
            return None
        if result["remember"]:
            self._remember_playlist = result
        return result

    # -------------------------------------------------------- 系列（清单）下载
    def _begin_run(self):
        """进入运行状态，重置进度显示。单链接与系列下载共用。"""
        self.cancel_event.clear()
        self.running = True
        self.start_btn.configure(state="disabled", bg="#C3C9F5")
        self.series_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self._clear_tasks()
        self.progress["value"] = 0
        self.total_pct.set("0%")
        self.speed_var.set("-")
        self.size_var.set("-")
        self.eta_var.set("-")
        self.file_var.set("正在准备…")
        self.status.set("正在准备…")

    def _choose_series(self):
        if self.running:
            return
        guess = os.path.join(DEFAULT_DIR, "零基础学英语", "episodes.csv")
        initial = os.path.dirname(guess) if os.path.exists(guess) else DEFAULT_DIR
        path = filedialog.askopenfilename(
            title="选择系列清单（CSV：序号,视频ID 或 序号,链接）",
            initialdir=initial,
            filetypes=[("CSV 清单", "*.csv"), ("文本文件", "*.txt"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            episodes = self._parse_episodes(path)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, "清单读取失败：%s" % exc)
            return
        if not episodes:
            messagebox.showwarning(
                APP_TITLE, "清单里没有有效行。\n\n格式：序号,视频ID\n例如：1,dQw4w9WgXcQ")
            return

        outdir = os.path.dirname(os.path.abspath(path))
        archive = os.path.join(outdir, ".archive.txt")
        done_ids = self._read_archive(archive)
        todo = [(num, vid) for num, vid in episodes if vid not in done_ids]
        skipped = len(episodes) - len(todo)

        if not todo:
            messagebox.showinfo(APP_TITLE, "清单里的 %d 集都已下载完成。\n\n目录：%s" % (len(episodes), outdir))
            return
        if not messagebox.askyesno(
                APP_TITLE,
                "清单共 %d 集，已完成 %d 集（自动跳过）。\n本次下载剩余 %d 集。\n\n"
                "保存到：%s\n\n开始下载吗？" % (len(episodes), skipped, len(todo), outdir)):
            return

        browser = COOKIES.get(self.cookie.get())
        if browser == "file":
            p = self.cookie_file.get().strip()
            if not p or not Path(p).exists():
                self._choose_cookie_file()
                p = self.cookie_file.get().strip()
                if not p or not Path(p).exists():
                    return
        elif browser and self._browser_running(browser):
            label = BROWSER_LABEL.get(browser, browser)
            if not messagebox.askyesno(
                    APP_TITLE,
                    "检测到 %s 正在运行，会锁住 Cookie 数据库。\n\n"
                    "是否改用「不需要登录」继续？" % label):
                return
            self.cookie.set("不需要")

        try:
            Path(outdir).mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, "无法创建保存目录：\n%s\n\n%s" % (outdir, exc))
            return
        self.outdir.set(outdir)

        self._begin_run()
        self._log("=" * 52)
        self._log("系列下载：清单 %d 集，跳过已完成 %d 集，本次 %d 集" % (len(episodes), skipped, len(todo)))
        self._log("保存到：%s" % outdir)
        opts = self._ydl_opts(outdir)
        self.worker = threading.Thread(
            target=self._series_worker, args=(todo, outdir, archive, opts), daemon=True)
        self.worker.start()

    def _parse_episodes(self, path):
        """解析清单：每行「序号,视频ID」或「序号,链接」。"""
        rows = []
        with open(path, "r", encoding="utf-8-sig", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = [x.strip() for x in re.split(r"[,\t]", line)]
                if len(parts) < 2:
                    parts = line.split()
                if len(parts) < 2:
                    continue
                num, vid = parts[0], parts[1]
                m = re.search(r"(?:v=|youtu\.be/|/shorts/|/embed/|/v/)([A-Za-z0-9_-]{6,})", vid)
                if m:
                    vid = m.group(1)
                if not re.fullmatch(r"[A-Za-z0-9_-]{6,}", vid):
                    continue
                rows.append((num, vid))
        return rows

    @staticmethod
    def _episode_tag(num):
        num = str(num).strip()
        if re.fullmatch(r"\d+", num):
            return "第%03d集" % int(num)
        try:
            return "第%05.1f集" % float(num)
        except ValueError:
            return "第%s集" % num

    @staticmethod
    def _read_archive(path):
        done = set()
        if not os.path.exists(path):
            return done
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 2:
                        done.add(parts[1].strip())
        except Exception:
            pass
        return done

    def _series_worker(self, todo, outdir, archive, base_opts):
        ok = fail = 0
        total = len(todo)
        for i, (num, vid) in enumerate(todo, 1):
            if self.cancel_event.is_set():
                break
            tag = self._episode_tag(num)
            iid = "s%d" % i
            self.q.put(("task_add", iid, "%s  youtu.be/%s" % (tag, vid), i, total))
            self.q.put(("task_state", iid, "running", "⬇ 下载中"))
            self.q.put(("status", "系列：第 %d/%d 集（%s）" % (i, total, tag)))
            opts = dict(base_opts)
            opts["outtmpl"] = os.path.join(outdir, tag + " %(title).80s [%(id)s].%(ext)s")
            opts["noplaylist"] = True
            opts["download_archive"] = archive
            opts["progress_hooks"] = [self._make_hook(iid)]
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download(["https://youtu.be/" + vid])
                ok += 1
                self.q.put(("task_state", iid, "done", "✓ 完成"))
            except Exception as exc:
                if self.cancel_event.is_set():
                    self.q.put(("task_state", iid, "fail", "⏹ 已取消"))
                    break
                fail += 1
                self.q.put(("task_state", iid, "fail", "✗ 失败"))
                self.q.put(("log", "%s 失败：%s" % (tag, self._translate_error(exc))))
        self.q.put(("finish", ok, fail))

    # -------------------------------------------------------- start
    def _start(self):
        if self.running:
            return
        try:
            urls = self._urls()
        except ValueError as exc:
            messagebox.showwarning(APP_TITLE, str(exc))
            return
        if not urls:
            messagebox.showwarning(APP_TITLE, "先把视频链接粘贴到上面的输入框。")
            return

        browser = COOKIES.get(self.cookie.get())
        if browser == "file":
            path = self.cookie_file.get().strip()
            if not path or not Path(path).exists():
                self._choose_cookie_file()
                path = self.cookie_file.get().strip()
                if not path or not Path(path).exists():
                    return
        elif browser and self._browser_running(browser):
            label = BROWSER_LABEL.get(browser, browser)
            if not messagebox.askyesno(
                    APP_TITLE,
                    "检测到 %s 正在运行，会锁住 Cookie 数据库导致读取失败。\n\n"
                    "是否改用「不需要登录」继续？（公开视频通常无需登录）\n"
                    "点「否」则先退出浏览器后再开始。" % label):
                return
            self.cookie.set("不需要")
            browser = None

        outdir = self.outdir.get().strip() or DEFAULT_DIR
        try:
            Path(outdir).mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, "无法创建保存目录：\n%s\n\n%s" % (outdir, exc))
            return
        self.outdir.set(outdir)

        self._remember_playlist = None  # 每次开始重置记忆
        self._begin_run()
        self._log("=" * 52)
        self._log("开始下载 %d 个链接，保存到 %s" % (len(urls), outdir))

        opts = self._ydl_opts(outdir)
        self.worker = threading.Thread(target=self._download_all, args=(urls, opts), daemon=True)
        self.worker.start()

    def _ydl_opts(self, outdir):
        quality = QUALITIES.get(self.quality.get(), "best")
        try:
            conc = int(self.concurrency.get())
        except ValueError:
            conc = 4
        opts = {
            "outtmpl": os.path.join(outdir, "%(title).60s [%(id)s].%(ext)s"),
            "noplaylist": not self.playlist.get(),
            "windowsfilenames": True,
            "merge_output_format": "mp4",
            "concurrent_fragment_downloads": conc,
            "retries": 10,
            "fragment_retries": 20,
            "socket_timeout": 30,
            "extractor_retries": 5,
            "retry_sleep": 3,
            "progress_hooks": [],
            "logger": QueueLogger(self.q),
            "quiet": True,
            "no_warnings": False,
            "noprogress": True,
        }
        proxy = self.proxy.get().strip()
        if proxy:
            opts["proxy"] = proxy
        if self.use_node.get() and self._node_ok:
            opts["js_runtimes"] = {"node": {}}
            opts["remote_components"] = ["ejs:github"]
        if self.playlist.get():
            opts["outtmpl"] = os.path.join(
                outdir, "%(playlist_title).50s", "%(title).55s [%(id)s].%(ext)s")

        if quality == "mp3":
            opts["format"] = "ba/b"
            opts["postprocessors"] = [{
                "key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
        elif quality == "2160":
            opts["format"] = "bv*[height<=2160]+ba/b[height<=2160]/b"
        elif quality == "1440":
            opts["format"] = "bv*[height<=1440]+ba/b[height<=1440]/b"
        elif quality == "1080":
            opts["format"] = "bv*[height<=1080]+ba/b[height<=1080]/b"
        elif quality == "720":
            opts["format"] = "bv*[height<=720]+ba/b[height<=720]/b"
        elif quality == "480":
            opts["format"] = "bv*[height<=480]+ba/b[height<=480]/b"
        else:
            opts["format"] = "bv*+ba/b"

        browser = COOKIES.get(self.cookie.get())
        if browser == "file":
            path = self.cookie_file.get().strip()
            if path:
                opts["cookiefile"] = path
        elif browser:
            opts["cookiesfrombrowser"] = (browser,)
        return opts

    # -------------------------------------------------------- progress hook
    def _make_hook(self, iid):
        """为单个任务生成进度回调，并行下载时各任务进度互不串扰。"""
        def hook(d):
            if self.cancel_event.is_set():
                raise Cancelled()
            status = d.get("status")
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done = d.get("downloaded_bytes") or 0
                pct = (done * 100.0 / total) if total else 0
                speed = d.get("speed")
                eta = d.get("eta")
                name = os.path.basename(d.get("filename") or "")
                pl_idx = d.get("playlist_index")
                pl_count = d.get("playlist_count")
                self.q.put(("progress", iid, pct, name, speed, done, total, eta, pl_idx, pl_count))
            elif status == "finished":
                self.q.put(("progress", iid, 100, "合并/转换中…", None, None, None, None, None, None))
        return hook

    # -------------------------------------------------------- worker
    def _download_all(self, urls, base_opts):
        """多链接下载：按「同时下载」数量并行执行，各任务进度独立上报。"""
        try:
            sim = max(1, int(self.sim_tasks.get()))
        except ValueError:
            sim = 2
        n = len(urls)
        sim = min(sim, n)
        items = []
        for i, url in enumerate(urls, 1):
            iid = "t%d" % i
            self.q.put(("task_add", iid, url, i, n))
            self.q.put(("task_state", iid, "wait", "⏳ 等待"))
            items.append((iid, url, i))
        if sim > 1:
            self.q.put(("log", "已启用并行下载：最多 %d 个任务同时进行。" % sim))
        counters = {"ok": 0, "fail": 0}
        cnt_lock = threading.Lock()

        def run_one(item):
            iid, url, i = item
            if self.cancel_event.is_set():
                self.q.put(("task_state", iid, "fail", "⏹ 已取消"))
                return
            self.q.put(("status", "第 %d/%d 个：解析中…" % (i, n)))
            try:
                with yt_dlp.YoutubeDL(base_opts) as ydl:
                    info = ydl.extract_info(url, download=False, process=False)
                    is_pl = info.get("_type") == "playlist" or "entries" in info
                opts = dict(base_opts)
                opts["progress_hooks"] = [self._make_hook(iid)]
                # 播放列表范围选择（弹窗串行化，避免多个并行任务同时弹框）
                if is_pl and not opts.get("noplaylist"):
                    with self._pl_lock:
                        choice = self._ask_playlist_range([url])
                    if choice is None:
                        self.q.put(("task_state", iid, "fail", "⏹ 已取消"))
                        self.q.put(("log", "[%d/%d] 用户取消播放列表选择。" % (i, n)))
                        with cnt_lock:
                            counters["fail"] += 1
                        return
                    if choice["mode"] == "single":
                        opts["noplaylist"] = True
                    elif choice["mode"] == "range":
                        opts["noplaylist"] = False
                        opts["playliststart"] = choice["start"]
                        if choice["end"]:
                            opts["playlistend"] = choice["end"]
                self.q.put(("task_state", iid, "running", "⬇ 下载中"))
                self.q.put(("log", "[%d/%d] %s" % (i, n, url)))
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download([url])
                with cnt_lock:
                    counters["ok"] += 1
                self.q.put(("task_state", iid, "done", "✓ 完成"))
                self.q.put(("log", "[%d/%d] 已完成。" % (i, n)))
            except Cancelled:
                self.q.put(("task_state", iid, "fail", "⏹ 已取消"))
            except Exception as exc:
                if self.cancel_event.is_set():
                    self.q.put(("task_state", iid, "fail", "⏹ 已取消"))
                    return
                with cnt_lock:
                    counters["fail"] += 1
                msg = self._translate_error(exc)
                self.q.put(("task_state", iid, "fail", "✗ 失败"))
                self.q.put(("log", "[%d/%d] 失败：%s" % (i, n, msg)))

        with ThreadPoolExecutor(max_workers=sim) as ex:
            list(ex.map(run_one, items))
        self.q.put(("finish", counters["ok"], counters["fail"]))

    def _translate_error(self, exc):
        msg = str(exc).strip() or exc.__class__.__name__
        low = msg.lower()
        if "could not copy chrome cookie database" in low:
            used = self.cookie.get().replace("使用 ", "").replace(" 登录信息", "")
            msg = ("读取 %s 的 Cookie 失败：浏览器正在运行锁住了数据库。"
                   "请完全退出浏览器，或改用 cookies.txt 文件。" % used)
        elif "app-bound encryption" in low or "failed to decrypt" in low:
            msg = "浏览器新版 Cookie 加密无法解密。请改用 Firefox 或导出 cookies.txt。"
        elif "failed to open cookie file" in low:
            msg = "Cookie 文件打不开，请确认是 Netscape 格式的 cookies.txt。"
        elif "sign in to confirm" in low or "not a bot" in low:
            msg = ("YouTube 要求人机验证。请：勾选「YouTube 加速(node)」并确认 Node 已安装，"
                   "或选择「使用 cookies.txt 文件」登录后重试，并发降到 2。")
        elif ("unable to download webpage" in low or "failed to resolve" in low
              or "timed out" in low or "connection" in low):
            msg = "网络访问失败：当前网络可能无法访问该站点，必要时请填写代理。"
        return msg

    def _cancel(self):
        if not self.running:
            return
        self.cancel_event.set()
        self.status.set("正在取消…")
        self._log("已请求取消，正在停止当前任务。")

    # -------------------------------------------------------- task list helpers
    def _clear_tasks(self):
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        self.tasks.clear()

    def _add_task(self, iid, url, idx, total):
        short = url if len(url) <= 60 else url[:57] + "..."
        self.tree.insert("", "end", iid=iid, values=("⏳ 等待", short, "0%", "-", "-", "-"), tags=("wait",))
        self.tasks[iid] = {"url": url, "idx": idx, "total": total, "state": "wait",
                           "bytes_done": 0, "bytes_total": 0, "speed": 0}

    def _set_task_state(self, iid, state, label):
        if iid not in self.tasks:
            return
        self.tasks[iid]["state"] = state
        vals = list(self.tree.item(iid, "values"))
        vals[0] = label
        self.tree.item(iid, values=vals, tags=(state,))

    def _update_task_progress(self, iid, pct, name, speed, done, total, eta, pl_idx, pl_count):
        if iid not in self.tasks:
            return
        t = self.tasks[iid]
        t["state"] = "running"
        if done is not None:
            t["bytes_done"] = done
        if total:
            t["bytes_total"] = total
        if speed:
            t["speed"] = speed
        vals = list(self.tree.item(iid, "values"))
        # name
        if name:
            display = name
            if pl_idx and pl_count:
                display = "P%d/%d  %s" % (pl_idx, pl_count, name)
            vals[1] = display if len(display) <= 55 else display[:52] + "..."
        vals[2] = "%.1f%%" % pct
        vals[3] = human_speed(speed)
        if eta not in (None, ""):
            vals[4] = human_eta(eta)
        if total:
            vals[5] = "%s/%s" % (human_size(done), human_size(total))
        self.tree.item(iid, values=vals, tags=("running",))
        # 总进度区：并行时汇总所有进行中任务
        active = [x for x in self.tasks.values() if x.get("state") == "running"]
        n_act = len(active)
        sum_done = sum(x.get("bytes_done") or 0 for x in active)
        sum_total = sum(x.get("bytes_total") or 0 for x in active)
        sum_speed = sum(x.get("speed") or 0 for x in active)
        agg_pct = (sum_done * 100.0 / sum_total) if sum_total else pct
        self.progress["value"] = max(0, min(100, agg_pct))
        self.total_pct.set("%.1f%%" % agg_pct)
        self.speed_var.set(human_speed(sum_speed or speed))
        if sum_total:
            self.size_var.set("%s / %s" % (human_size(sum_done), human_size(sum_total)))
        elif total:
            self.size_var.set("%s / %s" % (human_size(done), human_size(total)))
        agg_eta = None
        if sum_speed and sum_total > sum_done:
            agg_eta = (sum_total - sum_done) / sum_speed
        elif eta not in (None, ""):
            agg_eta = eta
        if agg_eta not in (None, ""):
            self.eta_var.set(human_eta(agg_eta))
        if n_act > 1:
            self.file_var.set("⚡ %d 个任务并行下载中" % n_act)
            self.status.set("并行 %d 个任务 · 总进度 %.0f%% · %s" %
                            (n_act, agg_pct, human_speed(sum_speed)))
        else:
            if name:
                self.file_var.set(name if len(name) <= 50 else name[:47] + "...")
            prefix = ""
            if pl_idx and pl_count:
                prefix = "P%d/%d · " % (pl_idx, pl_count)
            self.status.set("%s第 %d/%d 个 · %s%.0f%% · %s" %
                            (prefix, t["idx"], t["total"], prefix, pct, human_speed(speed)))

    # -------------------------------------------------------- poll loop
    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "log":
                    self._log(item[1])
                elif kind == "status":
                    self.status.set(item[1])
                elif kind == "recog":
                    self._show_recog(item[1])
                elif kind == "task_add":
                    _, iid, url, idx, total = item
                    self._add_task(iid, url, idx, total)
                elif kind == "task_state":
                    _, iid, state, label = item
                    if (state == "done" and self.tree.exists(iid)
                            and self.tree.item(iid, "values")[0].startswith("✗")):
                        pass  # 迟到的完成消息不覆盖失败状态
                    else:
                        self._set_task_state(iid, state, label)
                        if state == "done":
                            self._set_task_done(iid)
                elif kind == "progress":
                    (_, iid, pct, name, speed, done, total, eta, pl_idx, pl_count) = item
                    self._update_task_progress(iid, pct, name, speed, done, total, eta, pl_idx, pl_count)
                elif kind == "finish":
                    _, ok, fail = item
                    self._finish(ok, fail)
        except queue.Empty:
            pass
        self.root.after(110, self._poll)

    def _set_task_done(self, iid):
        if iid not in self.tasks:
            return
        vals = list(self.tree.item(iid, "values"))
        vals[0] = "✓ 完成"
        vals[2] = "100%"
        vals[3] = "-"
        vals[4] = "-"
        self.tree.item(iid, values=vals, tags=("done",))

    def _finish(self, ok, fail):
        self.running = False
        self.start_btn.configure(state="normal", bg=C["primary"])
        self.series_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.root.title(APP_TITLE)
        if self.cancel_event.is_set():
            self.status.set("已取消")
            self._log("任务已取消。可能留下 .part 临时文件，可手动删除。")
            return
        if fail == 0 and ok:
            self.progress["value"] = 100
            self.total_pct.set("100%")
            self.speed_var.set("-")
            self.eta_var.set("-")
        self.file_var.set("全部完成")
        self.status.set("完成：成功 %d 个，失败 %d 个" % (ok, fail))
        self._log("全部结束：成功 %d 个，失败 %d 个。" % (ok, fail))
        if fail == 0 and ok:
            messagebox.showinfo(APP_TITLE, "下载完成，共 %d 个。\n\n文件在：%s" % (ok, self.outdir.get()))
        elif fail:
            messagebox.showwarning(APP_TITLE, "有 %d 个下载失败，详情看下方任务列表和日志。" % fail)

    def _log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text.rstrip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _on_close(self):
        if self.running:
            if not messagebox.askyesno(APP_TITLE, "还在下载，确定退出吗？\n未完成的任务会中断。"):
                return
            self.cancel_event.set()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
