# -*- coding: utf-8 -*-
"""
ngrok 快速配置与映射工具 - 核心管理模块
=======================================
功能:
  1. 自动查找 / 一键下载 ngrok 可执行文件
  2. 一键写入 authtoken（等价 ngrok config add-authtoken）
  3. 可视化启动 / 停止多个隧道（http / https / tcp / tls）
  4. 通过 ngrok 本地管理 API 实时获取隧道公网地址与状态

仅使用 Python 标准库，无第三方依赖。
"""

from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Deque, List, Optional, Tuple

APP_NAME = "ngrok 快速配置与映射工具"
NGROK_DOWNLOAD_URL = "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip"
NGROK_DOWNLOAD_PAGE = "https://ngrok.com/download"
NGROK_REGIONS = ["默认", "us", "eu", "ap", "au", "sa", "jp", "in"]
PROTOCOLS = ["http", "https", "tcp", "tls"]
TUNNELS_FILE_NAME = "tunnels.json"


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def _exe_name() -> str:
    return "ngrok.exe" if os.name == "nt" else "ngrok"


def _popen_kwargs(**kw):
    """Windows 上隐藏子进程控制台窗口；POSIX 忽略。"""
    if os.name == "nt":
        kw.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
    return kw


def app_base_dir() -> Path:
    """程序基目录：源码运行取脚本目录；PyInstaller 打包后取 exe 所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def run_cmd(args: List[str], timeout: int = 60) -> Tuple[int, str]:
    """运行命令，返回 (退出码, 合并输出)。"""
    try:
        r = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, **_popen_kwargs()
        )
    except Exception as exc:  # noqa: BLE001
        return -1, str(exc)
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


# ---------------------------------------------------------------------------
# Windows Job Object：程序退出（包括异常/崩溃）时自动结束 ngrok 子进程
# ---------------------------------------------------------------------------

_WIN_JOB = {"job": None, "assign": None}


def _init_windows_job() -> None:
    """创建带 KILL_ON_JOB_CLOSE 的作业对象；失败时静默降级。"""
    if os.name != "nt" or _WIN_JOB["job"] is not None:
        return
    try:
        import ctypes
        from ctypes import wintypes

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
                ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_ulonglong),
                ("WriteOperationCount", ctypes.c_ulonglong),
                ("OtherOperationCount", ctypes.c_ulonglong),
                ("ReadTransferCount", ctypes.c_ulonglong),
                ("WriteTransferCount", ctypes.c_ulonglong),
                ("OtherTransferCount", ctypes.c_ulonglong),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            job, 9, ctypes.byref(info), ctypes.sizeof(info))  # JobObjectExtendedLimitInformation=9
        if not ok:
            kernel32.CloseHandle(job)
            return
        _WIN_JOB["job"] = job

        def assign(pid: int) -> bool:
            PROCESS_SET_QUOTA = 0x0100
            PROCESS_TERMINATE = 0x0001
            h = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)
            if not h:
                return False
            try:
                return bool(kernel32.AssignProcessToJobObject(job, h))
            finally:
                kernel32.CloseHandle(h)

        _WIN_JOB["assign"] = assign
    except Exception:  # noqa: BLE001
        _WIN_JOB["job"] = None
        _WIN_JOB["assign"] = None


def assign_to_job(pid: int) -> bool:
    """把子进程挂入作业对象；失败不影响功能。"""
    _init_windows_job()
    fn = _WIN_JOB["assign"]
    if fn is None:
        return False
    try:
        return fn(pid)
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# 查找 / 版本
# ---------------------------------------------------------------------------

def find_ngrok() -> Optional[str]:
    """按优先级查找 ngrok 可执行文件。"""
    candidates: List[str] = []
    env = os.environ.get("NGROK_PATH", "").strip()
    if env:
        candidates.append(env)
    found = shutil.which("ngrok") or shutil.which("ngrok.exe")
    if found:
        candidates.append(found)
    candidates.append(str(app_base_dir() / _exe_name()))  # 程序所在目录
    if os.name == "nt":
        for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("USERPROFILE", "")):
            if base:
                candidates.append(str(Path(base) / "ngrok" / _exe_name()))
    for c in candidates:
        if not c:
            continue
        p = Path(c)
        try:
            if p.is_file() and os.access(p, os.X_OK):
                return str(p.resolve())
        except OSError:
            continue
    # 兜底：从 PyInstaller 包内释放自带 ngrok（单文件 exe 场景）
    bundled = ensure_bundled_ngrok()
    if bundled:
        return bundled
    return None


def ensure_bundled_ngrok() -> Optional[str]:
    """首次运行时把打包进 exe 的 ngrok 释放到程序旁；目录只读时回退到用户目录。"""
    meipass = getattr(sys, "_MEIPASS", "")
    bundle = Path(meipass) / _exe_name() if meipass else None
    if bundle is None or not bundle.exists():
        return None
    for target in (app_base_dir(), Path.home() / ".ngrok-ui"):
        dest = target / _exe_name()
        try:
            if not dest.exists():
                target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(bundle, dest)
            return str(dest.resolve())
        except OSError:
            continue
    return None


def get_version(ngrok_bin: str) -> Optional[str]:
    code, out = run_cmd([ngrok_bin, "version"], timeout=10)
    if code != 0:
        return None
    m = re.search(r"ngrok version (\S+)", out)
    return m.group(1) if m else (out.strip() or None)


# ---------------------------------------------------------------------------
# 配置文件 / authtoken
# ---------------------------------------------------------------------------

def get_default_config_paths() -> List[Path]:
    """常见 ngrok 配置文件位置（Windows 优先 LOCALAPPDATA）。"""
    paths: List[Path] = []
    if os.name == "nt":
        for base_name in ("USERPROFILE", "APPDATA", "LOCALAPPDATA"):
            base = os.environ.get(base_name, "")
            if base:
                paths.append(Path(base) / "ngrok" / "ngrok.yml")
        up = Path(os.environ.get("USERPROFILE", str(Path.home())))
        paths.append(up / ".config" / "ngrok" / "ngrok.yml")
    else:
        paths.append(Path.home() / ".config" / "ngrok" / "ngrok.yml")
    seen = set()
    uniq: List[Path] = []
    for p in paths:
        s = str(p)
        if s not in seen:
            seen.add(s)
            uniq.append(p)
    return uniq


def get_existing_config_path() -> Optional[Path]:
    for p in get_default_config_paths():
        if p.exists():
            return p
    return None


def get_default_config_path() -> Path:
    return get_existing_config_path() or get_default_config_paths()[0]


def has_authtoken(config_path: Optional[Path] = None) -> bool:
    p = config_path or get_existing_config_path()
    if not p or not p.exists():
        return False
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return re.search(r"(?m)^\s*authtoken\s*:", text) is not None


def set_authtoken(ngrok_bin: str, token: str) -> Tuple[bool, str]:
    """调用 ngrok config add-authtoken 写入官方配置文件。"""
    token = (token or "").strip()
    if not token:
        return False, "authtoken 不能为空"
    code, out = run_cmd([ngrok_bin, "config", "add-authtoken", token], timeout=60)
    if code == 0:
        return True, out or "authtoken 已保存到 ngrok 配置文件"
    return False, out or f"配置失败（退出码 {code}）"


# ---------------------------------------------------------------------------
# 隧道模型
# ---------------------------------------------------------------------------

_TUNNEL_UID = itertools.count(1)


@dataclass
class Tunnel:
    uid: int = field(default_factory=lambda: next(_TUNNEL_UID), repr=False)
    name: str = ""
    protocol: str = "http"
    local_addr: str = "8080"
    subdomain: str = ""
    domain: str = ""
    region: str = ""
    basic_auth: str = ""
    # ---- 运行时（由 NgrokManager 维护）----
    proc: Optional[subprocess.Popen] = field(default=None, repr=False)
    api_port: int = 0
    public_url: str = ""
    status: str = "stopped"  # stopped / starting / running / error
    error: str = ""
    request_count: int = 0
    conn_count: int = 0
    _tmp_config: Optional[Path] = field(default=None, repr=False)

    @property
    def pid(self) -> Optional[int]:
        if self.proc is not None and self.proc.poll() is None:
            return self.proc.pid
        return None

    def to_dict(self) -> dict:
        """序列化为可持久化的定义（不含运行时状态）。"""
        return {
            "name": self.name,
            "protocol": self.protocol,
            "local_addr": self.local_addr,
            "subdomain": self.subdomain,
            "domain": self.domain,
            "region": self.region,
            "basic_auth": self.basic_auth,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Tunnel":
        return cls(
            name=str(d.get("name") or ""),
            protocol=str(d.get("protocol") or "http"),
            local_addr=str(d.get("local_addr") or "8080"),
            subdomain=str(d.get("subdomain") or ""),
            domain=str(d.get("domain") or ""),
            region=str(d.get("region") or ""),
            basic_auth=str(d.get("basic_auth") or ""),
        )

    def command_args(self, ngrok_bin: str, main_config: Optional[Path],
                     tmp_config: Path) -> List[str]:
        """构造 ngrok 命令行参数（主配置 + 临时配置合并，临时配置改 web_addr）。"""
        parts = [str(tmp_config)]
        if main_config is not None:
            parts.insert(0, str(main_config))
        cmd = [ngrok_bin, f"--config={','.join(parts)}", self.protocol, "--log=stdout"]
        if self.name:
            cmd += ["--name", self.name]
        if self.protocol in ("http", "https", "tls"):
            if self.subdomain:
                cmd += ["--subdomain", self.subdomain]
            if self.domain:
                cmd += ["--domain", self.domain]
            if self.basic_auth:
                cmd += ["--basic-auth", self.basic_auth]
        elif self.protocol == "tcp":
            if self.domain:
                cmd += ["--remote-addr", self.domain]  # domain 字段复用为远端地址
        if self.region:
            cmd += ["--region", self.region]
        cmd.append(self.local_addr)
        return cmd


# ---------------------------------------------------------------------------
# 管理器
# ---------------------------------------------------------------------------

class NgrokManager:
    def __init__(self) -> None:
        self.ngrok_bin: Optional[str] = find_ngrok()
        self.tunnels: List[Tunnel] = []
        self.log_lines: Deque[str] = deque(maxlen=4000)
        self._lock = threading.Lock()
        self._used_ports: set = set()

    # ---------- 基础信息 ----------
    def refresh_bin(self, path: Optional[str] = None) -> None:
        if path:
            p = Path(path)
            if p.is_file():
                self.ngrok_bin = str(p.resolve())
                return
        self.ngrok_bin = find_ngrok()

    def version(self) -> Optional[str]:
        return get_version(self.ngrok_bin) if self.ngrok_bin else None

    def config_path(self) -> Path:
        return get_default_config_path()

    def authtoken_configured(self) -> bool:
        return has_authtoken()

    # ---------- 配置 ----------
    def set_authtoken(self, token: str) -> Tuple[bool, str]:
        if not self.ngrok_bin:
            return False, "未找到 ngrok，请先在「快速配置」中指定或下载 ngrok"
        ok, msg = set_authtoken(self.ngrok_bin, token)
        if ok:
            self.log("authtoken 配置成功")
        return ok, msg

    def check_config(self) -> Tuple[bool, str]:
        if not self.ngrok_bin:
            return False, "未找到 ngrok"
        code, out = run_cmd([self.ngrok_bin, "config", "check"])
        return code == 0, (out or ("配置文件有效" if code == 0 else "配置文件无效"))

    # ---------- 隧道管理 ----------
    def add_tunnel(self, *, name: str = "", protocol: str = "http",
                   local_addr: str = "8080", subdomain: str = "", domain: str = "",
                   region: str = "", basic_auth: str = "") -> Tunnel:
        t = Tunnel(
            name=name.strip(), protocol=protocol, local_addr=local_addr.strip(),
            subdomain=subdomain.strip(), domain=domain.strip(),
            region=region.strip(), basic_auth=basic_auth.strip(),
        )
        if not t.name:
            base = f"{t.protocol}-{re.sub(r'[^0-9A-Za-z_.-]', '', t.local_addr) or 'tunnel'}"
            t.name = base
            i = 1
            while any(x.name == t.name for x in self.tunnels):
                i += 1
                t.name = f"{base}-{i}"
        with self._lock:
            self.tunnels.append(t)
        self.log(f"已添加隧道: {t.name}（{t.protocol} -> {t.local_addr}）")
        return t

    def remove_tunnel(self, t: Tunnel) -> None:
        self.stop_tunnel(t)
        with self._lock:
            if t in self.tunnels:
                self.tunnels.remove(t)

    def start_tunnel(self, t: Tunnel) -> Tuple[bool, str]:
        if not self.ngrok_bin:
            return False, "未找到 ngrok，请先在「快速配置」中指定或下载 ngrok"
        with self._lock:
            if t.pid is not None:
                return False, "该隧道已在运行"
            if t.status == "starting":
                return False, "该隧道正在启动中"
            t.status = "starting"
        try:
            t.api_port = self._alloc_api_port()
            main_cfg = get_existing_config_path()
            fd, tmp = tempfile.mkstemp(prefix="ngrok_ui_", suffix=".yml")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(f'version: "2"\nweb_addr: 127.0.0.1:{t.api_port}\n')
            t._tmp_config = Path(tmp)
            cmd = t.command_args(self.ngrok_bin, main_cfg, t._tmp_config)
            self.log(f"[{t.name}] 启动: {' '.join(cmd)}")
            kw = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                      stdin=subprocess.DEVNULL, bufsize=1, text=True,
                      encoding="utf-8", errors="replace")
            if os.name == "nt":
                kw["creationflags"] = subprocess.CREATE_NO_WINDOW
            t.proc = subprocess.Popen(cmd, **kw)
            assign_to_job(t.proc.pid)
            threading.Thread(target=self._read_proc_output, args=(t,), daemon=True).start()
        except Exception as exc:  # noqa: BLE001
            t.status = "error"
            t.error = str(exc)
            self._cleanup(t)
            return False, f"启动失败: {exc}"

        # 短等公网地址（此方法在后台线程执行，不阻塞界面）
        # 公网地址来源：本地 API 轮询 + ngrok 日志兜底解析（二者任一命中即上线）
        proc = t.proc
        deadline = time.time() + 25
        while time.time() < deadline and proc is not None and proc.poll() is None:
            url = self._try_get_public_url(t) or t.public_url
            if url:
                t.public_url = url
                t.status = "running"
                t.error = ""
                self.log(f"[{t.name}] 已上线: {url}")
                return True, url
            time.sleep(0.5)
        if t.proc is not proc:
            # 等待公网地址期间被用户手动停止
            return True, "已停止"
        if proc.poll() is not None:
            t.status = "error"
            t.error = f"进程提前退出（code={proc.returncode}）"
            return False, f"ngrok 进程提前退出（code={proc.returncode}），详见运行日志"
        t.status = "running" if t.public_url else "starting"
        return True, t.public_url or "已启动，正在获取公网地址…"

    def stop_tunnel(self, t: Tunnel) -> None:
        self.log(f"[{t.name}] 停止隧道 …")
        proc = t.proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            try:
                proc.wait(timeout=6)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            try:
                proc.stdout.close()
            except Exception:  # noqa: BLE001
                pass
        self._cleanup(t)
        t.proc = None
        t.public_url = ""
        t.request_count = 0
        t.conn_count = 0
        t.status = "stopped"
        t.error = ""
        self.log(f"[{t.name}] 已停止")

    def stop_all(self) -> None:
        for t in list(self.tunnels):
            self.stop_tunnel(t)

    # ---------- 隧道持久化 ----------
    def tunnels_file_path(self) -> Path:
        return app_base_dir() / TUNNELS_FILE_NAME

    def _fallback_tunnels_path(self) -> Path:
        return Path.home() / ".ngrok-ui" / TUNNELS_FILE_NAME

    def save_tunnels(self, path: Optional[Path] = None) -> bool:
        """保存隧道定义到 JSON（应用目录优先，失败回退到用户目录）。"""
        targets = [Path(path)] if path is not None else [
            self.tunnels_file_path(), self._fallback_tunnels_path()]
        data = {"version": 1, "tunnels": [t.to_dict() for t in self.tunnels]}
        for target in targets:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                               encoding="utf-8")
                tmp.replace(target)
                self.log(f"隧道配置已保存: {target}")
                return True
            except OSError as exc:
                last_err = exc
        self.log(f"保存隧道配置失败: {last_err}")
        return False

    def load_tunnels(self, path: Optional[Path] = None) -> int:
        """载入上次保存的隧道，返回载入条数。"""
        files = [Path(path)] if path is not None else [
            self.tunnels_file_path(), self._fallback_tunnels_path()]
        target = next((f for f in files if f.exists()), None)
        if target is None:
            return 0
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        added = 0
        with self._lock:
            for d in data.get("tunnels", []):
                if not isinstance(d, dict):
                    continue
                t = Tunnel.from_dict(d)
                if t.name and not any(x.name == t.name for x in self.tunnels):
                    self.tunnels.append(t)
                    added += 1
        if added:
            self.log(f"已载入 {added} 条保存的隧道")
        return added

    def refresh_status(self) -> None:
        """轮询本地 API，刷新所有运行中隧道的公网地址/请求数/状态。"""
        for t in list(self.tunnels):
            try:
                self._refresh_one(t)
            except Exception:  # noqa: BLE001
                pass

    # ---------- 下载 ----------
    def download_ngrok(self, dest_dir: Path,
                       progress: Optional[Callable[[float], None]] = None) -> Tuple[bool, str]:
        """自动下载官方 Windows amd64 版 ngrok 并解压到 dest_dir。"""
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / _exe_name()
        tmp_zip = dest_dir / "ngrok_download_tmp.zip"
        self.log("开始下载 ngrok（官方源）…")
        try:
            req = urllib.request.Request(
                NGROK_DOWNLOAD_URL, headers={"User-Agent": "Mozilla/5.0 ngrok-manager"})
            with urllib.request.urlopen(req, timeout=180) as resp, open(tmp_zip, "wb") as f:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    chunk = resp.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if progress is not None and total:
                        progress(done / total)
            with zipfile.ZipFile(tmp_zip) as zf:
                exe = next((n for n in zf.namelist() if n.endswith(_exe_name())),
                           zf.namelist()[0])
                with zf.open(exe) as src, open(dest, "wb") as out:
                    out.write(src.read())
            tmp_zip.unlink(missing_ok=True)
            self.ngrok_bin = str(dest.resolve())
            self.log(f"ngrok 已下载到: {dest}")
            return True, str(dest)
        except Exception as exc:  # noqa: BLE001
            return False, f"下载失败: {exc}"

    # ---------- 内部 ----------
    def _refresh_one(self, t: Tunnel) -> None:
        if t.proc is None:
            return
        if t.proc.poll() is not None:
            if t.status != "error":
                t.status = "error"
                t.error = f"进程已退出（code={t.proc.returncode}）"
            self._release_port(t.api_port)
            return
        try:
            data = self._api_get(t.api_port, "/api/tunnels", timeout=1.0)
        except Exception:  # noqa: BLE001
            return
        items = data.get("tunnels") or []
        if not items:
            return
        item = items[0]
        t.public_url = item.get("public_url", t.public_url)
        metrics = item.get("metrics") or {}
        t.request_count = (metrics.get("http") or {}).get("count", t.request_count)
        t.conn_count = (metrics.get("conns") or {}).get("count", t.conn_count)
        if t.public_url:
            t.status = "running"
            t.error = ""

    def _try_get_public_url(self, t: Tunnel) -> Optional[str]:
        try:
            data = self._api_get(t.api_port, "/api/tunnels", timeout=0.7)
        except Exception:  # noqa: BLE001
            return None
        items = data.get("tunnels") or []
        return items[0].get("public_url") if items else None

    def _api_get(self, port: int, path: str, timeout: float = 1.0) -> dict:
        url = f"http://127.0.0.1:{port}{path}"
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _alloc_api_port(self) -> int:
        for _ in range(100):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            if port not in self._used_ports:
                self._used_ports.add(port)
                return port
        raise RuntimeError("无法分配本地管理 API 端口")

    def _release_port(self, port: int) -> None:
        self._used_ports.discard(port)

    def _cleanup(self, t: Tunnel) -> None:
        self._release_port(t.api_port)
        if t._tmp_config is not None:
            try:
                t._tmp_config.unlink(missing_ok=True)
            except OSError:
                pass
            t._tmp_config = None

    def _read_proc_output(self, t: Tunnel) -> None:
        stream = t.proc.stdout if t.proc else None
        if stream is None:
            return
        try:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                self.log(f"[{t.name}] {line}")
                self._parse_proc_line(t, line)
        except Exception:  # noqa: BLE001
            pass

    def _parse_proc_line(self, t: Tunnel, line: str) -> None:
        """从 ngrok 日志兜底识别运行状态（本地 API 轮询失效时仍能正确显示）。"""
        # 1) 本地管理 API 端口：自动校正 t.api_port
        if "starting web service" in line:
            m = re.search(r"\baddr=127\.0\.0\.1:(\d+)", line)
            if m:
                port = int(m.group(1))
                if port > 0 and port != t.api_port:
                    self.log(f"[{t.name}] 本地 API 端口自动校正: {t.api_port} -> {port}")
                    t.api_port = port
        # 2) 公网地址：started tunnel 日志行里的 url=...
        if "started tunnel" in line and t.status != "stopped":
            m = re.search(r'\burl=(\S+)|["\']url["\']\s*:\s*["\']([^"\']+)', line)
            if m:
                url = (m.group(1) or m.group(2) or "").strip('"')
                if url:
                    t.public_url = url
                    t.status = "running"
                    t.error = ""

    def log(self, msg: str) -> None:
        self.log_lines.append(f"[{time.strftime('%H:%M:%S')}] {msg}")


if __name__ == "__main__":
    print("ngrok 路径:", find_ngrok())
    m = NgrokManager()
    print("版本:", m.version())
    print("配置文件:", m.config_path(), "存在:", m.config_path().exists())
    print("authtoken 已配置:", m.authtoken_configured())
