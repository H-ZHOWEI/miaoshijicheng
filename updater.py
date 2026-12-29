# -*- coding: utf-8 -*-
"""
喵时纪程 - 内置版本更新模块（桌面端定型标准）
- version.json 清单：version / download_url / notes / sha256 / size / pub_date / mandatory
- 检查更新：清单直链优先 + 多镜像并发 + 按版本号取最高 + 每条带 ?_t= 破缓存（不用 jsDelivr）
- 下载：1 字节 Range 探测 -> 最多 5 路并发分段 -> 每段独立重试/续传 -> 镜像轮流 -> MZ+size+SHA256 校验
- 交互：顶部常驻版本号 + 检查更新；启动后台静默检查；非模态横幅（立即更新/跳过此版本/稍后再说）
- 安装：程序内 os.rename 旧 exe 为 .bak 再写入新文件；失败还原且绝不退出
- 重启：剔除 PyInstaller 环境变量 + PYINSTALLER_RESET_ENVIRONMENT=1；app.quit + 3 秒 os._exit 兜底
"""
import os
import sys
import json
import time
import hashlib
import threading
import urllib.request
import urllib.error
import subprocess
import queue
from concurrent.futures import ThreadPoolExecutor, as_completed

# ---------------- 可配置常量 ----------------
REPO_OWNER = "H-ZHOWEI"
REPO_NAME = "miaoshijicheng"
MANIFEST_PATH = "version.json"
EXE_NAME = "喵时纪程.exe"

# 清单候选地址（gh-proxy 国内加速优先 → raw 直连 → GitHub API 兜底；不用 jsDelivr）
# 关键：本机可能注入 HTTP_PROXY/HTTPS_PROXY 本地代理，默认 urlopen 会走它导致 27 秒超时。
# 因此所有请求统一走 _open_url（先绕过代理直连、失败再回退系统代理），与「喵想奇记」一致。
def _manifest_urls():
    raw = "https://raw.githubusercontent.com/%s/%s/main/%s" % (REPO_OWNER, REPO_NAME, MANIFEST_PATH)
    return [
        "https://gh-proxy.com/" + raw,
        raw,
        "https://github.com/%s/%s/raw/main/%s" % (REPO_OWNER, REPO_NAME, MANIFEST_PATH),
        "https://api.github.com/repos/%s/%s/contents/%s" % (REPO_OWNER, REPO_NAME, MANIFEST_PATH),
    ]

# 下载镜像模板：{url} 为原始 raw 直链
_DOWNLOAD_MIRRORS = [
    "https://gh-proxy.com/{url}",
    "{url}",
    "https://github.com/%s/%s/raw/main/{path}" % (REPO_OWNER, REPO_NAME),
    "https://ghproxy.net/{url}",
]

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) UpdateClient/2.0"

# ---- 绕过系统代理的直连 opener（与喵想奇记一致，实测直连 0.1s vs 走代理 27s）----
_OPENER_DIRECT = None


def _get_direct_opener():
    global _OPENER_DIRECT
    if _OPENER_DIRECT is None:
        _OPENER_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return _OPENER_DIRECT


def _open_url(url, timeout=10, headers=None, data=None):
    """打开更新相关 URL：先绕过系统代理直连，失败再回退系统代理。
    本机若被注入本地代理(VPN/WorkBuddy 代理)，默认 opener 会走它而卡到超时。"""
    hdrs = {"User-Agent": _UA}
    if headers:
        hdrs.update(headers)
    last_err = None
    for opener in (_get_direct_opener(), urllib.request.build_opener()):
        try:
            req = urllib.request.Request(url, data=data, headers=hdrs)
            return opener.open(req, timeout=timeout)
        except Exception as e:
            last_err = e
    raise last_err


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def parse_version(v):
    """按数字分段比较，1.10 > 1.9"""
    parts = []
    for seg in str(v).strip().lstrip("vV").split("."):
        num = "".join(ch for ch in seg if ch.isdigit())
        parts.append(int(num) if num else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _http_get(url, timeout=10, headers=None):
    h = {"Accept": "application/vnd.github+json"}
    if headers:
        h.update(headers)
    resp = _open_url(url, timeout=timeout, headers=h)
    try:
        return resp.read(), dict(resp.headers)
    finally:
        resp.close()


# 最近一次清单检查的诊断信息（每个镜像的结果），供界面失败时展示具体原因。
_LAST_FETCH_ERRORS = []


def _source_name(u):
    if "gh-proxy.com" in u:
        return "gh-proxy 加速"
    if "ghproxy.net" in u:
        return "ghproxy.net"
    if "api.github.com" in u:
        return "GitHub API"
    return "GitHub 直连"


def fetch_manifest(timeout=10):
    """串行请求清单镜像，收集所有成功结果并按版本号取最高。
    - 串行（而非并发）：开 Steam++ 等代理软件时，并发多源会互相拖累导致全部超时，是「一直无法检查」的根因。
    - 取最高（而非第一个成功即返回）：刚发版时 raw/gh-proxy 的 CDN 缓存可能还是旧版本，
      GitHub API 源无缓存、返回真实版本；取最高可避免被旧缓存误报「已是最新」，保证能升级到修复版。
    返回 (info, source_name) 或 (None, None)。诊断信息写入 _LAST_FETCH_ERRORS。"""
    global _LAST_FETCH_ERRORS
    _LAST_FETCH_ERRORS = []
    stamp = str(int(time.time() * 1000))
    urls = [u + ("&" if "?" in u else "?") + "_t=" + stamp for u in _manifest_urls()]
    results = {}  # source_name -> info

    for u in urls:
        name = _source_name(u)
        try:
            data, _ = _http_get(u, timeout=timeout)
            text = data.decode("utf-8-sig", "ignore").strip()
            if not text.startswith("{"):
                raise ValueError("响应不是 JSON（可能被网关拦截）")
            info = json.loads(text)
            # GitHub API contents 接口返回 base64 包裹的文件内容
            if isinstance(info, dict) and info.get("encoding") == "base64":
                import base64
                info = json.loads(base64.b64decode(info.get("content", "")).decode("utf-8"))
            if "version" not in info:
                raise ValueError("JSON 缺少 version 字段")
            results[name] = info
            _LAST_FETCH_ERRORS.append("%s: v%s" % (name, info.get("version")))
        except Exception as e:
            _LAST_FETCH_ERRORS.append("%s: %s: %s" % (name, type(e).__name__, str(e)[:120]))

    if not results:
        return None, None
    # 按版本号取最高（避免 CDN 旧缓存误报）
    best_name = max(results.keys(), key=lambda n: parse_version(results[n]["version"]))
    return results[best_name], best_name


def _download_url_variants(download_url):
    """生成下载候选地址列表"""
    variants = []
    for tpl in _DOWNLOAD_MIRRORS:
        if "{url}" in tpl:
            variants.append(tpl.format(url=download_url))
        elif "{path}" in tpl:
            path = download_url.split("/main/")[-1] if "/main/" in download_url else MANIFEST_PATH
            variants.append(tpl.format(path=path))
    return variants


def head_probe(url, timeout=8):
    """HEAD 或 1 字节 Range 探测，返回 (是否支持, 总大小)"""
    try:
        resp = _open_url(url, timeout=timeout, headers={"Range": "bytes=0-0"})
        try:
            cr = resp.headers.get("Content-Range", "")
            total = None
            if "/" in cr:
                try:
                    total = int(cr.split("/")[-1])
                except Exception:
                    pass
            if total is None:
                cl = resp.headers.get("Content-Length")
                total = int(cl) if cl else None
            return True, total
        finally:
            resp.close()
    except Exception:
        return False, None


def _fetch_range(url, start, end, dest, retries=3):
    """下载单个分段 [start,end] 写入 dest 对应偏移，成功返回 True"""
    last = None
    for attempt in range(retries):
        try:
            resp = _open_url(url, timeout=30, headers={"Range": "bytes=%d-%d" % (start, end)})
            try:
                data = resp.read()
            finally:
                resp.close()
            expected = end - start + 1
            if len(data) != expected:
                raise IOError("分段长度不符 %d != %d" % (len(data), expected))
            with open(dest, "r+b") as f:
                f.seek(start)
                f.write(data)
            return True
        except Exception as e:
            last = e
            time.sleep(0.5 * (attempt + 1))
    return False


def download_file(download_url, dest_path, total_size, progress_cb=None, log_cb=None, max_workers=5):
    """多镜像 + 分段并发下载，带进度与日志回调。成功返回 True"""
    def log(msg):
        if log_cb:
            log_cb(str(msg))

    def prog(p):
        if progress_cb:
            progress_cb(p)

    variants = _download_url_variants(download_url)
    # 探测哪个镜像可用
    base = None
    for u in variants:
        ok, size = head_probe(u)
        if ok:
            base = u
            if size:
                total_size = size
            log("命中下载镜像: %s" % u.split("/")[2])
            break
    if not base:
        # Range 探测可能被部分 CDN 拒绝（返回 404/403），但不代表文件不可下载。
        # 用第一个候选 + 清单已知的 size 直接走单流下载兜底，避免误判"不可达"。
        log("Range 探测未通过，改用单流直连下载")
        base = variants[0] if variants else download_url
        try:
            resp = _open_url(base, timeout=60)
            code = resp.status if hasattr(resp, "status") else resp.getcode()
            cl = resp.headers.get("Content-Length")
            resp.close()
            if cl:
                total_size = int(cl)
            if code and code < 400:
                log("单流通道可用: %s" % base.split("/")[2])
        except Exception as e:
            log("单流探测失败: %s" % e)
            return False
    if not base:
        log("所有下载镜像均不可达")
        return False

    # 预分配文件
    try:
        with open(dest_path, "wb") as f:
            f.truncate(total_size)
    except Exception as e:
        log("创建文件失败: %s" % e)
        return False

    if not total_size or total_size <= 0:
        log("无法获取文件大小，改用单流下载")
        try:
            resp = _open_url(base, timeout=60)
            try:
                with open(dest_path, "wb") as f:
                    total = 0
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                        total += len(chunk)
                        if total_size:
                            prog(min(1.0, total / total_size))
            finally:
                resp.close()
            prog(1.0)
            return True
        except Exception as e:
            log("单流下载失败: %s" % e)
            return False

    chunk = max(1, total_size // max_workers)
    ranges = []
    for i in range(max_workers):
        s = i * chunk
        e = total_size - 1 if i == max_workers - 1 else (s + chunk - 1)
        ranges.append((s, e))

    done = [0]
    lock = threading.Lock()
    failed = False

    def task(rng):
        nonlocal failed
        s, e = rng
        # 每个镜像轮流重试
        m = variants
        for attempt in range(len(m) * 2):
            u = m[attempt % len(m)]
            if _fetch_range(u, s, e, dest_path, retries=1):
                with lock:
                    done[0] += (e - s + 1)
                    prog(min(1.0, done[0] / total_size))
                return True
        with lock:
            failed = True
        return False

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        list(ex.map(task, ranges))

    if failed:
        log("部分分段下载失败")
        return False
    prog(1.0)
    return True


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verify_file(path, info):
    """MZ + size + SHA256 三重校验，返回 (ok, 原因)"""
    try:
        with open(path, "rb") as f:
            if f.read(2) != b"MZ":
                return False, "文件不是有效的 Windows 程序（MZ 头校验失败）"
    except Exception as e:
        return False, "无法读取下载文件: %s" % e
    size = info.get("size")
    actual = os.path.getsize(path)
    if size and actual != int(size):
        return False, "文件大小不符（实际 %d，预期 %s）" % (actual, size)
    sha = info.get("sha256")
    if sha:
        got = sha256_of(path)
        if got.lower() != str(sha).lower():
            return False, "文件校验码不符（可能被篡改或下载不完整）"
    return True, "校验通过"


def install_new_exe(new_path, exe_path):
    """程序内自替换：旧 exe 改名 .bak，写入新版。失败还原且绝不退出。返回 (ok, 副本路径或原因)"""
    bak = exe_path + ".bak"
    side = os.path.join(os.path.dirname(exe_path), "喵时纪程_新版.exe")
    try:
        if os.path.exists(bak):
            try:
                os.remove(bak)
            except Exception:
                pass
        os.rename(exe_path, bak)  # Windows 允许重命名运行中的 exe
        with open(new_path, "rb") as src, open(exe_path, "wb") as dst:
            dst.write(src.read())
        with open(exe_path, "rb") as f:
            if f.read(2) != b"MZ":
                raise IOError("新文件 MZ 校验失败")
        # 放一份到隔壁供双击
        try:
            with open(new_path, "rb") as src, open(side, "wb") as dst:
                dst.write(src.read())
        except Exception:
            side = exe_path
        return True, side
    except Exception as e:
        # 还原
        try:
            if os.path.exists(bak) and not os.path.exists(exe_path):
                os.rename(bak, exe_path)
        except Exception:
            pass
        return False, "安装失败: %s（已还原原程序）" % e


# 只清理「启动超过 1 小时」的 _MEI 残留目录；最近 1 小时内创建的可能是
# 其他正在运行的实例（用户双击开了多个窗口），不能删，否则会误伤对方。
_MEI_KEEP_SECONDS = 3600

# 喵时纪程打包时把 application-note.ico 放进解压目录，可用它识别「这是我们自己的 _MEI」；
# 绝不能去删别的软件（喵想奇记/喵踪时录/...）的 _MEI 目录，否则会破坏正在运行的其他软件。
_MEI_MARKER = "application-note.ico"


def cleanup_old_mei():
    """启动时清理历史残留 _MEI 目录（PyInstaller onefile 会堆到 GB 级）。

    三条红线：
    1) 跳过当前进程正在使用的解压目录（sys._MEIPASS）——否则会删掉本进程的
       _ssl.pyd / libssl 等文件，导致后续所有 HTTPS 请求报
       `URLError: [Errno 2] No such file or directory: ...\\Temp\\_MEIxxxxx\\...`，
       这正是「检查更新一直失败」的真正根因。
    2) 只清「带本程序标记文件 application-note.ico」的目录——其他软件的 _MEI 一个都不能碰。
    3) 只清创建超过 1 小时的目录——避免误删另一个刚启动、正在运行的实例。"""
    import tempfile
    import shutil
    import time as _time
    base = tempfile.gettempdir()
    cur = getattr(sys, "_MEIPASS", None)
    try:
        cur_norm = os.path.normcase(os.path.abspath(cur)) if cur else None
    except Exception:
        cur_norm = None
    now = _time.time()
    try:
        for name in os.listdir(base):
            if name.startswith("_MEI") and name[4:].isdigit():
                p = os.path.join(base, name)
                try:
                    if cur_norm and os.path.normcase(os.path.abspath(p)) == cur_norm:
                        continue  # 跳过本进程自己的解压目录
                    if not os.path.exists(os.path.join(p, _MEI_MARKER)):
                        continue  # 不是喵时纪程的目录，绝不碰（可能是别的运行中的软件）
                    try:
                        if now - os.path.getmtime(p) < _MEI_KEEP_SECONDS:
                            continue  # 最近 1 小时内创建的，可能是其他正在运行的实例
                    except Exception:
                        pass
                    shutil.rmtree(p, ignore_errors=True)
                except Exception:
                    pass
    except Exception:
        pass


# ---------------- 单实例锁 ----------------
# 同一时间只允许运行一个喵时纪程窗口：避免两个实例互删 _MEI 临时目录、
# 抢占同一份数据文件写入。用 Windows 命名互斥量实现——进程退出时系统
# 自动释放，不怕崩溃后残留锁文件把软件锁死。
_SINGLE_INSTANCE_NAME = "Local\\MiaoShiJiCheng_SingleInstance_v1"
_instance_mutex_handle = None   # 全局持有句柄，防止被 GC 关闭导致锁失效
_ERROR_ALREADY_EXISTS = 183
_WAIT_OBJECT_0 = 0
_WAIT_ABANDONED = 0x80   # 旧进程被 os._exit 强杀时互斥量处于「被放弃」态，等待者收到此值，
                          # 表示已成功接管所有权（对我们同样算获得锁成功）


def acquire_single_instance(restart_wait_ms=20000):
    """获取单实例锁。返回 (ok, reason)：
      ok=True  -> 本进程为唯一实例，锁持有至进程退出
      ok=False -> 已有实例在运行（或更新重启等待超时），调用方应提示并退出
    更新重启场景（环境变量 MSJC_RESTARTING=1）会等待旧进程退出后接管锁，
    否则新进程会被误判为「重复打开第二个」而无法完成更新。"""
    global _instance_mutex_handle
    if sys.platform != "win32":
        return True, ""
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        h = kernel32.CreateMutexW(None, True, _SINGLE_INSTANCE_NAME)
        if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            # 已有实例持有锁
            if os.environ.get("MSJC_RESTARTING") == "1":
                # 更新重启：旧进程 quit 后由 3 秒 os._exit 兜底退出，
                # 等待它真正退出、系统释放互斥量后接管所有权。
                wait_r = kernel32.WaitForSingleObject(h, restart_wait_ms)
                if wait_r in (_WAIT_OBJECT_0, _WAIT_ABANDONED):
                    _instance_mutex_handle = h
                    os.environ.pop("MSJC_RESTARTING", None)
                    return True, ""
                kernel32.CloseHandle(h)
                return False, "等待旧版本退出超时"
            kernel32.CloseHandle(h)
            return False, "已有实例"
        # 本进程创建并持有互斥量（不 ReleaseMutex，进程退出时系统自动释放）
        _instance_mutex_handle = h
        os.environ.pop("MSJC_RESTARTING", None)
        return True, ""
    except Exception:
        # 极端情况下拿不到锁也保守放行，避免把用户锁在门外打不开软件
        return True, ""


def focus_existing_window():
    """重复打开时把已运行的窗口激活到前台，给出直观反馈。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        u32 = ctypes.windll.user32
        u32.FindWindowW.restype = ctypes.c_void_p
        u32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        u32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        hwnd = u32.FindWindowW(None, "喵时纪程 - 工作事件记录")
        if hwnd:
            u32.ShowWindow(ctypes.c_void_p(hwnd), 9)   # SW_RESTORE
            u32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    except Exception:
        pass


def restart_app():
    """重启：剔除 PyInstaller 环境变量，设 RESET，quit 后 3 秒 os._exit 兜底"""
    exe_path = sys.executable
    env = os.environ.copy()
    for k in ["_MEIPASS2", "_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE"]:
        env.pop(k, None)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    # 标记这是「更新重启」：新进程启动时需等待旧进程退出释放单实例锁，
    # 否则会被误判成「重复打开第二个」而退出，导致更新后打不开。
    env["MSJC_RESTARTING"] = "1"
    try:
        subprocess.Popen([exe_path], env=env, cwd=app_dir())
    except Exception:
        pass
    # 由调用方安排 root.quit() + 3 秒 os._exit 兜底
    threading.Timer(3.0, lambda: os._exit(0)).start()


# ---------------- UI 集成 ----------------
class UpdateController:
    """把检查更新集成进 Tk 界面：抬头版本号 + 检查按钮 + 非模态横幅"""
    def __init__(self, root, current_version, app_title="喵时纪程"):
        self.root = root
        self.current_version = current_version
        self.app_title = app_title
        self.info = None
        self.source = None
        self.skipped_version = None
        self.manifest_url_override = None
        self._checking = False
        self._downloading = False
        self._auto_retry_count = 0  # 网络失败后自动重试次数（递增间隔 30s/60s/120s，最多 3 次）
        self._retry_delays = (30, 60, 120)
        self.header = None
        self.banner = None
        self.log_lines = []

    def build_header(self, parent):
        """返回抬头 Frame，含版本号、检查按钮、状态标签、进度条"""
        import tkinter as tk
        from tkinter import ttk
        f = ttk.Frame(parent)
        self.version_label = ttk.Label(f, text="%s · v%s" % (self.app_title, self.current_version),
                                       font=("Microsoft YaHei", 9), foreground="#7f8c8d")
        self.version_label.pack(side=tk.LEFT)
        self.status_label = ttk.Label(f, text="", font=("Microsoft YaHei", 9))
        self.status_label.pack(side=tk.LEFT, padx=(12, 0))
        self.check_btn = ttk.Button(f, text="检查更新", command=self.check_manual)
        self.check_btn.pack(side=tk.RIGHT)
        self.restore_btn = ttk.Button(f, text="恢复默认更新地址", command=self.restore_default, state="disabled")
        self.restore_btn.pack(side=tk.RIGHT, padx=(0, 6))
        self.progress = ttk.Progressbar(f, mode="determinate", length=160)
        self.progress.pack(side=tk.RIGHT, padx=(0, 6))
        # 检测到新版时常驻启用，即使横幅被关掉也能随时更新
        self.update_btn = ttk.Button(f, text="立即更新", command=self.start_download, state="disabled")
        self.update_btn.pack(side=tk.RIGHT, padx=(0, 6))
        self.log_label = ttk.Label(parent, text="", font=("Microsoft YaHei", 8), foreground="#95a5a6",
                                   anchor="w", wraplength=900, justify="left")
        self.log_label.pack(fill=tk.X, padx=0, pady=(0, 2))
        self.header = f
        return f

    def _set_status(self, text, color=None):
        self.root.after(0, lambda: (self.status_label.config(text=text),
                                    self.status_label.config(foreground=color) if color else None))

    def _log(self, msg):
        self.log_lines.append(msg)
        self.log_lines = self.log_lines[-2:]
        text = " | ".join(self.log_lines)
        self.root.after(0, lambda: self.log_label.config(text=text))

    def _set_progress(self, p):
        self.root.after(0, lambda: self.progress.config(value=p * 100))

    def check_background(self):
        """启动后台静默检查"""
        if self._checking or self._downloading:
            return
        threading.Thread(target=self._do_check, args=(False,), daemon=True).start()

    def check_manual(self):
        if self._checking or self._downloading:
            return
        self.check_btn.config(state="disabled")
        # 手动点检查时，把自动重试计数归零，让本次点击立即发起一次检查
        self._auto_retry_count = 0
        threading.Thread(target=self._do_check, args=(True,), daemon=True).start()

    def _do_check(self, manual):
        self._checking = True
        self._set_status("检查中…")
        info, src = fetch_manifest()
        self._checking = False
        # 手动点过检查按钮的，无论成功失败都恢复按钮可用
        if manual:
            self.root.after(0, lambda: self.check_btn.config(state="normal"))
        if not info:
            self.root.after(0, lambda: self.update_btn.config(state="disabled"))
            # 网络暂时不可用：不报红、不弹窗，只在状态栏给中性提示，后台按递增间隔自动重试。
            # 把每个镜像的具体失败原因写进日志行，方便定位（不再笼统一句"无法检查"）。
            detail = " | ".join(_LAST_FETCH_ERRORS) if _LAST_FETCH_ERRORS else "无诊断信息"
            self._log("检查失败: " + detail)
            if manual:
                self.root.after(0, lambda: self._show_banner(
                    "检查更新失败", "所有更新源均不可用：\n%s\n\n请检查网络或代理软件（如 Steam++）后重试。" % detail,
                    [("重试", self.check_manual), ("关闭", self.dismiss_banner)]))
            if self._auto_retry_count < len(self._retry_delays):
                delay = self._retry_delays[self._auto_retry_count]
                self._auto_retry_count += 1
                self._set_status("暂无法检查更新 · %ds 后自动重试" % delay, "#95a5a6")
                def _auto_retry():
                    if self._checking or self._downloading:
                        return  # 用户正在手动检查/下载，不打扰
                    threading.Thread(target=self._do_check, args=(False,), daemon=True).start()
                self.root.after(delay * 1000, _auto_retry)
            else:
                # 重试次数用尽：安静地停在中性提示，不再骚扰用户；用户可随时手动点检查重新触发
                self._set_status("暂无法检查更新 · 可稍后手动重试", "#95a5a6")
            return
        # 检查成功，重置自动重试计数
        self._auto_retry_count = 0
        self.info, self.source = info, src
        online = info.get("version", "0")
        self._set_status("线上版本 v%s · 来源 %s" % (online, src))
        if parse_version(online) > parse_version(self.current_version):
            self.root.after(0, lambda: self.update_btn.config(state="normal"))
            if self.skipped_version == online and not manual:
                return  # 跳过只对该版本且只对启动检查生效
            notes = info.get("notes", "")
            title = "发现新版本 v%s" % online
            msg = notes if notes else "有新版本可用，是否立即更新？"
            btns = [("立即更新", self.start_download)]
            if not manual:
                btns.append(("跳过此版本", lambda: self._skip(online)))
            btns.append(("稍后再说", self.dismiss_banner))
            self.root.after(0, lambda: self._show_banner(title, msg, btns))
        else:
            self.root.after(0, lambda: self.update_btn.config(state="disabled"))
        if parse_version(online) < parse_version(self.current_version):
            self._set_status("线上版本 v%s（比本机旧，可能用了测试源）· %s" % (online, src), "#e67e22")
            self.root.after(0, lambda: self.restore_btn.config(state="normal"))
            if manual:
                self.root.after(0, lambda: self._show_banner("版本提示",
                                "线上清单版本 v%s 比本机 v%s 旧，你可能在使用测试更新地址。"
                                % (online, self.current_version), [("关闭", self.dismiss_banner)]))
        else:
            if manual:
                self._set_status("已是最新版本", "#27ae60")
                self.root.after(0, lambda: self._show_banner("已是最新", "当前已是最新版本 v%s。" % self.current_version,
                                                              [("关闭", self.dismiss_banner)]))
            else:
                self._set_status("已是最新版本 · %s" % src, "#27ae60")

    def _skip(self, ver):
        self.skipped_version = ver
        self.dismiss_banner()

    def restore_default(self):
        self.manifest_url_override = None
        self.skipped_version = None
        self.restore_btn.config(state="disabled")
        self._set_status("已恢复默认更新地址")
        self.check_manual()

    def _show_banner(self, title, msg, buttons):
        self.dismiss_banner()
        import tkinter as tk
        from tkinter import ttk
        # 必须插到「抬头所在的容器」并紧跟抬头之后。若直接 pack 到 root，
        # 由于主界面 main_frame 已先 pack(fill=BOTH, expand=True) 占满 root，
        # 后 pack 的横幅会被挤到窗口最底部甚至裁掉，导致「立即更新」按钮看不见。
        header = getattr(self, "header", None)
        host = header.master if header is not None else self.root
        self.banner = ttk.Frame(host)
        if header is not None:
            self.banner.pack(fill=tk.X, side=tk.TOP, after=header, padx=10, pady=(0, 6))
        else:
            self.banner.pack(fill=tk.X, side=tk.TOP)
        top = ttk.Frame(self.banner)
        top.pack(fill=tk.X, padx=10, pady=(6, 2))
        ttk.Label(top, text=title, font=("Microsoft YaHei", 11, "bold"), foreground="#2980b9").pack(side=tk.LEFT)
        ttk.Button(top, text="×", width=2, command=self.dismiss_banner).pack(side=tk.RIGHT)
        ttk.Label(self.banner, text=msg, wraplength=900, justify="left",
                  font=("Microsoft YaHei", 9)).pack(fill=tk.X, padx=10, pady=(0, 4))
        bf = ttk.Frame(self.banner)
        bf.pack(fill=tk.X, padx=10, pady=(0, 8))
        for text, cmd in buttons:
            ttk.Button(bf, text=text, command=cmd).pack(side=tk.LEFT, padx=(0, 8))

    def dismiss_banner(self):
        if self.banner is not None:
            try:
                self.banner.destroy()
            except Exception:
                pass
            self.banner = None

    def start_download(self):
        if not self.info or self._downloading:
            return
        self.dismiss_banner()
        self._downloading = True
        self.check_btn.config(state="disabled")
        self.update_btn.config(state="disabled")
        threading.Thread(target=self._do_download, daemon=True).start()

    def _do_download(self):
        info = self.info
        url = info.get("download_url", "")
        if not url:
            self._set_status("更新失败：清单缺少下载地址", "#e67e22")
            self._downloading = False
            return
        self._set_status("准备下载…")
        import tempfile
        tmp = os.path.join(tempfile.gettempdir(), "miaoshijicheng_update.exe")
        ok = download_file(url, tmp, info.get("size"), progress_cb=self._set_progress, log_cb=self._log)
        if not ok:
            self._set_status("下载失败", "#e67e22")
            self._downloading = False
            self.root.after(0, lambda: self._show_banner("下载失败", "更新包下载不完整，请检查网络后重试。",
                                                          [("重试", self.start_download), ("关闭", self.dismiss_banner)]))
            return
        vok, reason = verify_file(tmp, info)
        if not vok:
            self._set_status("校验失败", "#e67e22")
            self._downloading = False
            self.root.after(0, lambda: self._show_banner("校验失败", reason,
                                                          [("重试", self.start_download), ("关闭", self.dismiss_banner)]))
            return
        self._set_status("安装中…")
        exe_path = sys.executable
        if not getattr(sys, "frozen", False):
            self._downloading = False
            self._set_status("开发环境：跳过自替换", "#e67e22")
            self.root.after(0, lambda: self._show_banner("开发模式",
                            "当前非打包环境，新版本已下载到临时目录：\n%s" % tmp, [("关闭", self.dismiss_banner)]))
            return
        iok, extra = install_new_exe(tmp, exe_path)
        if not iok:
            self._set_status("安装失败", "#e67e22")
            self._downloading = False
            self.root.after(0, lambda: self._show_banner("安装失败", extra, [("关闭", self.dismiss_banner)]))
            return
        self._set_status("安装完成 v%s" % info.get("version"), "#27ae60")
        self._downloading = False
        self.root.after(0, lambda: self._show_banner("更新完成",
                        "新版本已安装。是否立即重启？若不重启，可从目录里的『喵时纪程_新版.exe』启动新版。",
                        [("立即重启", self._do_restart), ("稍后重启", self.dismiss_banner)]))

    def _do_restart(self):
        restart_app()
        self.root.after(0, self.root.quit)
