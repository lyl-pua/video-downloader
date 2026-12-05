# -*- coding: utf-8 -*-
"""视频下载器 · WebView 版后端。

界面由 ui/index.html 渲染（与高保真设计稿同一套视觉），
本文件只负责下载能力：解析、队列、历史、设置。
"""
import json
import multiprocessing
import os
import re
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

# 无控制台打包（--noconsole）时 stdout/stderr 为 None，部分库写入会异常
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import webview
import yt_dlp

APP_TITLE = "视频下载器"
APP_VERSION = "3.0.0"

DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "VideoDownloader"
DATA_DIR.mkdir(parents=True, exist_ok=True)
SETTINGS_FILE = DATA_DIR / "settings.json"
HISTORY_FILE = DATA_DIR / "history.json"

DEFAULT_SETTINGS = {
    "outdir": r"F:\video",
    "quality": "best",
    "concurrency": 4,
    "simultaneous": 2,
    "theme": "light",
    "proxy": "",
    "cookie": "none",
    "cookie_file": "",
    "playlist": False,
    "use_node": True,
}

COOKIE_MODES = {"none": None, "edge": "edge", "chrome": "chrome",
                "firefox": "firefox", "file": "file"}
BROWSER_PROCESS = {"edge": "msedge.exe", "chrome": "chrome.exe", "firefox": "firefox.exe"}
BROWSER_LABEL = {"edge": "Edge", "chrome": "Chrome", "firefox": "Firefox"}


class Cancelled(Exception):
    pass


def resource_dir():
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(default, dict):
            merged = dict(default)
            merged.update(data or {})
            return merged
        return data
    except Exception:
        return default


def save_json(path, data):
    try:
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        pass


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


def fmt_for_quality(q):
    """画质选择 -> yt-dlp format 字符串。"""
    if q == "mp3":
        return "ba/b"
    if not q or q == "best":
        return "bv*+ba/b"
    try:
        h = int(q)
    except (TypeError, ValueError):
        return "bv*+ba/b"
    return "bv*[height<=%d]+ba/b[height<=%d]/b" % (h, h)


class Api:
    def __init__(self):
        self.settings = load_json(SETTINGS_FILE, DEFAULT_SETTINGS)
        self.history = load_json(HISTORY_FILE, [])
        self.tasks = {}
        self.order = []
        self.events = {}
        self.threads = {}
        self.lock = threading.Lock()
        self.seq = 0
        self.node_ok = bool(shutil.which("node"))

    # ------------------------------------------------------------ 基础信息
    def bootstrap(self):
        try:
            ver = yt_dlp.version.__version__
        except Exception:
            ver = "未知"
        return {
            "app": {"title": APP_TITLE, "version": APP_VERSION},
            "settings": self.settings,
            "deps": {
                "ytdlp": ver,
                "ffmpeg": bool(shutil.which("ffmpeg")),
                "node": self.node_ok,
            },
            "defaults": {
                "outdir": self.settings.get("outdir") or DEFAULT_SETTINGS["outdir"],
                "proxy": self._detect_proxy(),
            },
            "history": self._history_view(),
            "tasks": self._tasks_view(),
        }

    def save_settings(self, payload):
        if isinstance(payload, dict):
            self.settings.update(payload)
            save_json(SETTINGS_FILE, self.settings)
        return {"ok": True, "settings": self.settings}

    def pick_folder(self):
        try:
            win = webview.windows[0]
            res = win.create_file_dialog(webview.FOLDER_DIALOG,
                                         directory=self.settings.get("outdir") or "")
            if res:
                path = res[0] if isinstance(res, (list, tuple)) else res
                self.settings["outdir"] = os.path.normpath(path)
                save_json(SETTINGS_FILE, self.settings)
                return {"ok": True, "path": self.settings["outdir"]}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": False, "error": "cancelled"}

    def pick_cookie_file(self):
        try:
            win = webview.windows[0]
            res = win.create_file_dialog(
                webview.OPEN_DIALOG, allow_multiple=False,
                file_types=("Cookies 文本 (*.txt)", "所有文件 (*.*)"))
            if res:
                path = res[0] if isinstance(res, (list, tuple)) else res
                self.settings["cookie_file"] = path
                self.settings["cookie"] = "file"
                save_json(SETTINGS_FILE, self.settings)
                return {"ok": True, "path": path, "settings": self.settings}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": False, "error": "cancelled"}

    def open_folder(self, path=None):
        target = path or self.settings.get("outdir") or DEFAULT_SETTINGS["outdir"]
        try:
            Path(target).mkdir(parents=True, exist_ok=True)
            os.startfile(target)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def open_file(self, path):
        try:
            if path and Path(path).exists():
                os.startfile(path)
                return {"ok": True}
            return {"ok": False, "error": "文件不存在"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------ 解析
    def _base_opts(self, with_progress=False):
        s = self.settings
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "retries": 10,
            "fragment_retries": 20,
            "socket_timeout": 30,
            "extractor_retries": 5,
            "retry_sleep": 3,
            "merge_output_format": "mp4",
            "windowsfilenames": True,
            "concurrent_fragment_downloads": max(1, int(s.get("concurrency") or 4)),
        }
        proxy = (s.get("proxy") or "").strip()
        if proxy:
            opts["proxy"] = proxy
        if s.get("use_node") and self.node_ok:
            opts["js_runtimes"] = {"node": {}}
            opts["remote_components"] = ["ejs:github"]
        mode = COOKIE_MODES.get(s.get("cookie") or "none")
        if mode == "file":
            p = (s.get("cookie_file") or "").strip()
            if p:
                opts["cookiefile"] = p
        elif mode:
            opts["cookiesfrombrowser"] = (mode,)
        return opts

    def parse(self, url):
        url = (url or "").strip()
        if not re.match(r"^https?://", url, re.I):
            return {"ok": False, "error": "这不是一个有效链接，请检查后重试。"}
        opts = self._base_opts()
        opts.update({"skip_download": True})
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False, process=False)
            is_pl = info.get("_type") == "playlist" or "entries" in info
            if is_pl:
                count = None
                try:
                    entries = info.get("entries")
                    if entries is not None:
                        count = len(list(entries))
                except Exception:
                    count = None
                return {"ok": True, "kind": "playlist", "url": url,
                        "title": (info.get("title") or "播放列表").strip(),
                        "count": count,
                        "thumbnail": info.get("thumbnail") or "",
                        "uploader": info.get("uploader") or info.get("channel") or "",
                        "heights": [], "duration": None, "subs": []}
            with yt_dlp.YoutubeDL(opts) as ydl2:
                full = ydl2.extract_info(url, download=False, process=True)
            heights = sorted({f.get("height") for f in (full.get("formats") or [])
                              if f.get("height") and f.get("vcodec") not in (None, "none")},
                             reverse=True)
            subs = []
            for key in ("subtitles", "automatic_captions"):
                for lang in (full.get(key) or {}).keys():
                    if lang not in subs:
                        subs.append(lang)
            return {
                "ok": True, "kind": "video", "url": url,
                "title": (full.get("title") or "").strip() or url,
                "thumbnail": full.get("thumbnail") or "",
                "uploader": full.get("uploader") or full.get("channel") or "",
                "duration": full.get("duration"),
                "heights": heights,
                "subs": subs[:12],
                "extractor": full.get("extractor_key") or "",
            }
        except Exception as exc:
            return {"ok": False, "error": self._translate(exc)}

    # ------------------------------------------------------------ 任务
    def _new_task(self, url, title="", quality=None, subtitle=False):
        self.seq += 1
        tid = "t%d" % self.seq
        task = {
            "id": tid,
            "url": url,
            "title": title or url,
            "quality": quality or self.settings.get("quality") or "best",
            "subtitle": bool(subtitle),
            "state": "queued",
            "pct": 0.0,
            "speed": 0,
            "eta": None,
            "done": 0,
            "total": 0,
            "file": "",
            "error": "",
            "created": time.time(),
            "pl_index": None,
            "pl_count": None,
        }
        with self.lock:
            self.tasks[tid] = task
            self.order.append(tid)
            self.events[tid] = threading.Event()
        return tid

    def start(self, payload):
        """payload: {url, title, quality, subtitle} 或 {items:[...]}"""
        items = []
        if isinstance(payload, dict) and payload.get("items"):
            items = payload["items"]
        elif isinstance(payload, dict):
            items = [payload]
        started = []
        for it in items:
            url = (it.get("url") or "").strip()
            if not re.match(r"^https?://", url, re.I):
                continue
            tid = self._new_task(url, it.get("title") or "",
                                 it.get("quality"), it.get("subtitle"))
            started.append(tid)
            self._spawn(tid)
        return {"ok": bool(started), "ids": started}

    def _spawn(self, tid):
        t = threading.Thread(target=self._run_task, args=(tid,), daemon=True)
        self.threads[tid] = t
        t.start()

    def _task_opts(self, task):
        s = self.settings
        outdir = s.get("outdir") or DEFAULT_SETTINGS["outdir"]
        Path(outdir).mkdir(parents=True, exist_ok=True)
        opts = self._base_opts()
        opts["outtmpl"] = os.path.join(outdir, "%(title).70s [%(id)s].%(ext)s")
        opts["noplaylist"] = not s.get("playlist")
        q = task["quality"]
        opts["format"] = fmt_for_quality(q)
        if q == "mp3":
            opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                       "preferredcodec": "mp3",
                                       "preferredquality": "192"}]
        if task.get("subtitle"):
            opts["writesubtitles"] = True
            opts["writeautomaticsub"] = True
            opts["subtitleslangs"] = ["zh-Hans", "zh-CN", "zh", "en"]
            opts["postprocessors"] = opts.get("postprocessors", []) + [
                {"key": "FFmpegEmbedSubtitle", "already_have_subtitle": False}]
        return opts

    def _run_task(self, tid):
        task = self.tasks.get(tid)
        ev = self.events.get(tid)
        if not task or not ev:
            return

        def hook(d):
            if ev.is_set():
                raise Cancelled()
            status = d.get("status")
            with self.lock:
                if status == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    done = d.get("downloaded_bytes") or 0
                    task["state"] = "running"
                    task["pct"] = round(done * 100.0 / total, 1) if total else task["pct"]
                    task["speed"] = d.get("speed") or 0
                    task["eta"] = d.get("eta")
                    task["done"] = done
                    task["total"] = total
                    task["pl_index"] = d.get("playlist_index")
                    task["pl_count"] = d.get("playlist_count")
                    name = os.path.basename(d.get("filename") or "")
                    if name:
                        task["current"] = name
                elif status == "finished":
                    task["state"] = "processing"
                    task["pct"] = 100.0
                    task["speed"] = 0
                    task["file"] = d.get("filename") or task.get("file") or ""

        try:
            opts = self._task_opts(task)
            opts["progress_hooks"] = [hook]
            with self.lock:
                task["state"] = "running"
                task["error"] = ""
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(task["url"], download=True)
                if not task.get("file"):
                    try:
                        task["file"] = ydl.prepare_filename(info)
                    except Exception:
                        pass
            with self.lock:
                task["state"] = "done"
                task["pct"] = 100.0
                task["speed"] = 0
                task["eta"] = 0
                title = task.get("title")
                if info and info.get("title"):
                    title = info["title"]
                    task["title"] = title
                entry = {
                    "id": tid,
                    "title": title,
                    "path": task.get("file") or "",
                    "quality": task["quality"],
                    "size": task.get("total") or 0,
                    "time": time.time(),
                }
            self._add_history(entry)
        except Cancelled:
            with self.lock:
                task["state"] = "paused"
                task["speed"] = 0
        except Exception as exc:
            if ev.is_set():
                with self.lock:
                    task["state"] = "paused"
                return
            with self.lock:
                task["state"] = "failed"
                task["error"] = self._translate(exc)
                task["speed"] = 0

    def pause_task(self, tid):
        ev = self.events.get(tid)
        if ev:
            ev.set()
        return {"ok": True}

    def resume_task(self, tid):
        task = self.tasks.get(tid)
        ev = self.events.get(tid)
        if not task:
            return {"ok": False}
        if ev:
            ev.clear()
        else:
            self.events[tid] = threading.Event()
        with self.lock:
            task["state"] = "queued"
            task["error"] = ""
        self._spawn(tid)
        return {"ok": True}

    def cancel_task(self, tid):
        ev = self.events.get(tid)
        if ev:
            ev.set()
        self.remove_task(tid, keep_event=True)
        return {"ok": True}

    def remove_task(self, tid, keep_event=False):
        with self.lock:
            self.tasks.pop(tid, None)
            if tid in self.order:
                self.order.remove(tid)
            if not keep_event:
                self.events.pop(tid, None)
        return {"ok": True}

    def get_tasks(self):
        return {"tasks": self._tasks_view()}

    def _tasks_view(self):
        with self.lock:
            return [dict(self.tasks[t]) for t in self.order if t in self.tasks]

    # ------------------------------------------------------------ 历史
    def _add_history(self, entry):
        self.history.insert(0, entry)
        self.history = self.history[:200]
        save_json(HISTORY_FILE, self.history)

    def _history_view(self):
        return list(self.history)

    def get_history(self):
        return {"history": self._history_view()}

    def delete_history(self, hid):
        self.history = [h for h in self.history if h.get("id") != hid]
        save_json(HISTORY_FILE, self.history)
        return {"ok": True, "history": self.history}

    def clear_history(self):
        self.history = []
        save_json(HISTORY_FILE, self.history)
        return {"ok": True}

    # ------------------------------------------------------------ 杂项
    def _detect_proxy(self):
        import socket
        for proto, port in (("http", 7897), ("http", 7890), ("http", 7891),
                            ("socks5", 7898), ("socks5", 7899),
                            ("http", 10809), ("socks5", 10808), ("socks5", 1080)):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.4)
                ok = s.connect_ex(("127.0.0.1", port)) == 0
                s.close()
                if ok:
                    return "%s://127.0.0.1:%d" % (proto, port)
            except Exception:
                continue
        return ""

    def detect_proxy(self):
        return {"proxy": self._detect_proxy()}

    def _translate(self, exc):
        msg = str(exc).strip() or exc.__class__.__name__
        low = msg.lower()
        if "could not copy chrome cookie database" in low:
            msg = "读取浏览器 Cookie 失败：浏览器正在运行锁住了数据库。请完全退出浏览器，或改用 cookies.txt 文件。"
        elif "app-bound encryption" in low or "failed to decrypt" in low:
            msg = "浏览器新版 Cookie 加密无法解密，请改用 Firefox 或导出 cookies.txt。"
        elif "failed to open cookie file" in low:
            msg = "Cookie 文件打不开，请确认是 Netscape 格式的 cookies.txt。"
        elif "sign in to confirm" in low or "not a bot" in low:
            msg = "站点要求人机验证。请勾选 YouTube 加速(node)，或改用 cookies.txt 登录，并把同时下载降到 1~2。"
        elif "unable to download webpage" in low or "failed to resolve" in low \
                or "timed out" in low or "connection" in low:
            msg = "网络访问失败：当前网络可能无法访问该站点，请在设置中填写代理。"
        elif "private" in low or "members-only" in low or "login" in low:
            msg = "该内容需要登录，请在设置中选择浏览器登录信息或 cookies.txt。"
        return msg


def main():
    multiprocessing.freeze_support()
    api = Api()
    ui = resource_dir() / "ui" / "index.html"
    window = webview.create_window(
        APP_TITLE,
        url=str(ui),
        js_api=api,
        width=1080,
        height=700,
        min_size=(900, 600),
        background_color="#F7F8FA",
        text_select=False,
    )
    webview.start(debug=bool(os.environ.get("VD_DEBUG")))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        err = traceback.format_exc()
        log = DATA_DIR / "crash.log"
        try:
            log.write_text(err, encoding="utf-8")
        except Exception:
            pass
        raise
