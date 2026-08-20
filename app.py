# -*- coding: utf-8 -*-
"""
ngrok 快速配置与映射工具 - 图形界面 (v1.1)
运行: python app.py（无需第三方库）
"""

from __future__ import annotations

import atexit
import queue
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from ngrok_manager import (
    APP_NAME,
    NGROK_DOWNLOAD_PAGE,
    NGROK_REGIONS,
    PROTOCOLS,
    NgrokManager,
    app_base_dir,
)

# ---------------------------- 配色 ----------------------------
BG = "#f3f5f7"            # 页面背景
FG = "#1f2328"            # 主文字
PANEL = "#ffffff"         # 卡片背景
BORDER = "#d8dee4"        # 边框
ACCENT = "#2f6feb"        # 强调色（蓝）
ACCENT_HOVER = "#1f5fd0"
ACCENT_LIGHT = "#e3efff"  # 选中行背景
HEADER_BG = "#1f2530"     # 顶部栏深色
MUTED = "#5b6570"
OK = "#1a7f37"
WARN = "#b98900"
ERR = "#cf222e"

FONT = ("Microsoft YaHei UI", 10)
FONT_BOLD = ("Microsoft YaHei UI", 10, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 17, "bold")
FONT_SMALL = ("Microsoft YaHei UI", 9)
FONT_MONO = ("Consolas", 9)

COLS = ("name", "proto", "local", "target", "status", "public", "req", "api", "pid")
STATUS_TEXT = {"stopped": "已停止", "starting": "启动中", "running": "运行中", "error": "错误"}


def resource_path(rel: str) -> Path:
    """资源路径：源码运行取脚本目录，PyInstaller 打包后取内嵌资源目录。"""
    meipass = getattr(sys, "_MEIPASS", "")
    if getattr(sys, "frozen", False) and meipass:
        return Path(meipass) / rel
    return Path(__file__).resolve().parent / rel


def _rounded_rect(canvas, x1, y1, x2, y2, r, **kw):
    """用平滑多边形绘制圆角矩形。"""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


class PillTab(tk.Canvas):
    """自绘的胶囊式页签按钮：选中态蓝色胶囊，无系统主题干扰。"""
    HEIGHT = 34

    def __init__(self, master, text, command, bg=BG, inactive_fg=MUTED,
                 hover_bg="#e7ebf0", active_bg=ACCENT, active_fg="#ffffff"):
        self._text = text
        self._cmd = command
        self._bg = bg
        self._inactive_fg = inactive_fg
        self._hover_bg = hover_bg
        self._active_bg = active_bg
        self._active_fg = active_fg
        self._font = FONT
        self._font_bold = FONT_BOLD
        self._active = False
        self._hover = False
        w = tkfont.Font(font=self._font).measure(text) + 44
        super().__init__(master, width=w, height=self.HEIGHT, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Button-1>", lambda _e: self._cmd())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self._draw()

    def set_active(self, active: bool) -> None:
        self._active = active
        self._draw()

    def _set_hover(self, on: bool) -> None:
        self._hover = on
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = int(self["width"]), int(self["height"])
        r = h / 2
        if self._active:
            _rounded_rect(self, 1, 1, w - 1, h - 1, r,
                          fill=self._active_bg, outline=self._active_bg)
            fg, font = self._active_fg, self._font_bold
        elif self._hover:
            _rounded_rect(self, 1, 1, w - 1, h - 1, r,
                          fill=self._hover_bg, outline=self._hover_bg)
            fg, font = FG, self._font
        else:
            fg, font = self._inactive_fg, self._font
        self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=font)

# ---------------------------- 映射原理文档 ----------------------------
DOC_SECTIONS = [
    ("h1", "ngrok 映射原理速览\n"),
    ("body",
     "\nngrok 是一个“内网穿透 / 反向代理”工具：它把运行在你自己电脑（或内网）上的服务，"
     "通过 ngrok 官方的边缘节点（Edge）暴露成一个公网 HTTPS/HTTP 地址，"
     "别人用这个公网地址就能访问到你本地的服务。\n\n"),
    ("h2", "一、为什么要“穿透”\n"),
    ("body",
     "你的电脑通常在 NAT / 路由器 / 防火墙后面，没有独立的公网 IP，外网无法直接连入。"
     "ngrok 的思路是：让本地的 ngrok 客户端“主动”向外连接 ngrok 云服务器，并保持一条长连接。\n\n"),
    ("h2", "二、一次完整请求的映射流程\n"),
    ("code",
     "访问者浏览器\n"
     "    │  HTTPS 请求  https://xxx.ngrok-free.app\n"
     "    ▼\n"
     "ngrok 边缘节点（公网，全球多个节点）\n"
     "    │  ① 边缘节点收到请求，经“已建立的长连接隧道”转发\n"
     "    ▼\n"
     "你本地的 ngrok 客户端（ngrok.exe）\n"
     "    │  ② 客户端把请求转发到本地端口，如 127.0.0.1:8080\n"
     "    ▼\n"
     "你的本地服务（Web / 数据库 / 任意 TCP 服务）\n"
     "    │  ③ 响应按原路返回\n"
     "    ▼\n"
     "访问者浏览器看到结果\n"),
    ("body", "\n"),
    ("h2", "三、关键概念\n"),
    ("bullet",
     "1. 反向连接（方向相反）：不是“外网连入”，而是“本地主动连出”。"
     "本地客户端启动时主动连接 ngrok 云端并保持长连接，"
     "因此无需公网 IP、无需路由器端口映射、无需开放入站防火墙端口。\n"),
    ("bullet",
     "2. 长连接 + 多路复用：本地与云端之间只有一条持久 TCP 连接，"
     "所有公网请求都在这条连接上多路复用传输，避免每个请求都重新握手，"
     "这也是“隧道 / 映射”一词的由来。\n"),
    ("bullet",
     "3. authtoken 的作用：ngrok 靠 authtoken 识别你的账户，"
     "用于分配隧道配额、绑定自定义域名、统计流量。authtoken 保存在本地配置文件 ngrok.yml 中，"
     "等价命令：ngrok config add-authtoken <token>。\n"),
    ("bullet",
     "4. 本地管理接口（本工具实时状态的数据来源）：ngrok 客户端启动后会监听 127.0.0.1:4040"
     "（可在配置中用 web_addr 修改），提供 REST 接口：\n"
     "     GET /api/tunnels        列出当前隧道与公网地址\n"
     "     GET /api/requests/http  最近请求记录\n"
     "     GET /api/status         运行状态\n"
     "   本工具为每个隧道分配独立的 web_addr 端口，因此可以同时管理多个隧道。\n"),
    ("bullet",
     "5. 各协议适用场景：\n"
     "     http/https : 把本地 HTTP 服务暴露成公网 HTTP/HTTPS 地址，支持子域名、自定义域名、Basic Auth\n"
     "     tcp        : 暴露任意 TCP 端口，如 MySQL 3306、SSH 22、游戏服务器\n"
     "     tls        : 暴露 TLS 服务，如自签证书的 HTTPS 应用\n"),
    ("bullet",
     "6. 免费版限制：同时运行的隧道数量、公网地址、自定义域名等受账户套餐限制；"
     "若启动后立即失败且日志中出现 402 / 429 等错误，通常是配额或权限问题。\n"),
]

class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_NAME} v1.2.1")
        self.geometry("1160x800")
        self.minsize(1020, 720)

        self.mgr = NgrokManager()
        self.mgr.load_tunnels()  # 载入上次保存的隧道
        self._result_queue: "queue.Queue" = queue.Queue()
        self._refreshing = False
        self._log_seen = 0
        self._log_max_lines = 1500
        self._downloading = False

        self._setup_style()
        self._build_ui()
        self._apply_icon()
        self._update_tunnel_table()
        self._refresh_ngrok_info()
        self.after(2000, self._tick)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        atexit.register(self._on_exit)

    def _apply_icon(self) -> None:
        """设置窗口 / 任务栏图标（打包后从内嵌资源加载）。"""
        self._icon_photo = None
        try:
            ico = resource_path("icons/app.ico")
            if ico.exists():
                self.iconbitmap(default=str(ico))
        except Exception:  # noqa: BLE001
            pass
        try:
            png = resource_path("icons/app.png")
            if png.exists():
                photo = tk.PhotoImage(file=str(png))
                self.iconphoto(True, photo)
                self._icon_photo = photo  # 防止被垃圾回收
        except Exception:  # noqa: BLE001
            pass

    # ============================ 样式 ============================
    def _setup_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:  # noqa: BLE001
            pass
        style.configure(".", font=FONT, background=BG, foreground=FG)
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=FG)

        style.configure("TButton", background="#f6f8fa", foreground=FG, borderwidth=1,
                        relief="flat", focusthickness=0, padding=(12, 6))
        style.map("TButton",
                  background=[("active", "#e9edf1"), ("pressed", "#d8dee4")],
                  bordercolor=[("active", "#c0c8d1")])
        style.configure("Accent.TButton", background=ACCENT, foreground="white", borderwidth=0,
                        relief="flat", padding=(14, 7), focusthickness=0)
        style.map("Accent.TButton",
                  background=[("active", ACCENT_HOVER), ("pressed", ACCENT_HOVER),
                              ("disabled", "#9cc1f5")],
                  foreground=[("disabled", "#ffffff")])
        style.configure("Dark.TButton", background="#2d333b", foreground="#e6edf3",
                        borderwidth=0, relief="flat", padding=(12, 6))
        style.map("Dark.TButton", background=[("active", "#3b434e"), ("pressed", "#444c58")])

        style.configure("TEntry", fieldbackground="white", bordercolor=BORDER,
                        lightcolor=BORDER, darkcolor=BORDER, padding=5)
        style.configure("TCombobox", fieldbackground="white", bordercolor=BORDER, padding=3)
        style.map("TCombobox", fieldbackground=[("readonly", "white")])

        style.configure("Treeview", background="white", fieldbackground="white",
                        foreground=FG, rowheight=28, bordercolor=BORDER, relief="flat")
        style.configure("Treeview.Heading", font=FONT_BOLD, background="#eef1f4",
                        foreground=FG, relief="flat", padding=6)
        style.map("Treeview", background=[("selected", ACCENT_LIGHT)],
                  foreground=[("selected", FG)])
        style.map("Treeview.Heading", background=[("active", "#e4e8ec")])

        style.configure("Vertical.TScrollbar", background="#d3d9df", troughcolor=BG,
                        bordercolor=BG, arrowcolor=MUTED)
        style.configure("Horizontal.TScrollbar", background="#d3d9df", troughcolor=BG,
                        bordercolor=BG, arrowcolor=MUTED)

    # ============================ 基础组件 ============================
    def _card(self, parent: tk.Widget) -> tk.Frame:
        return tk.Frame(parent, bg=PANEL, highlightbackground=BORDER,
                        highlightthickness=1, bd=0)

    def _label(self, parent: tk.Widget, text: str = "", kind: str = "body",
               bg: str = PANEL) -> tk.Label:
        opts = {"bg": bg, "anchor": "w"}
        if kind == "section":
            opts.update({"fg": FG, "font": FONT_BOLD})
        elif kind == "muted":
            opts.update({"fg": MUTED})
        else:
            opts.update({"fg": FG})
        return tk.Label(parent, text=text, **opts)

    def _entry(self, parent: tk.Widget, var: tk.StringVar, width: int = 20,
               show: str = "") -> tk.Entry:
        return tk.Entry(parent, textvariable=var, width=width, show=show, font=FONT,
                        bg="white", fg=FG, relief="flat", bd=0, insertbackground=FG,
                        highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)

    def _section_header(self, parent: tk.Widget, text: str) -> tk.Frame:
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", padx=14, pady=(12, 8))
        tk.Frame(row, bg=ACCENT, width=4, height=16).pack(side="left")
        tk.Label(row, text=text, font=FONT_BOLD, bg=PANEL, fg=FG).pack(side="left", padx=(8, 0))
        return row

    # ============================ 界面搭建 ============================
    def _build_ui(self) -> None:
        self._build_header()
        self._build_tabbar()
        self.pages = {key: tk.Frame(self, bg=BG) for key in ("config", "tunnel", "doc")}
        self.tab_config = self.pages["config"]
        self.tab_tunnel = self.pages["tunnel"]
        self.tab_doc = self.pages["doc"]
        self._build_config_tab()
        self._build_tunnel_tab()
        self._build_doc_tab()
        self._show_tab("config")
        self._build_statusbar()

    def _build_tabbar(self) -> None:
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=14, pady=(14, 0))
        self.tab_btns = {}
        for key, text in (("config", "快速配置"), ("tunnel", "隧道映射"), ("doc", "映射原理")):
            pill = PillTab(bar, text, command=lambda k=key: self._show_tab(k))
            pill.pack(side="left", padx=(0, 8))
            self.tab_btns[key] = pill
        tk.Frame(bar, bg=BORDER, height=1).pack(fill="x", side="bottom", pady=(8, 0))

    def _show_tab(self, key: str) -> None:
        for k, page in self.pages.items():
            if k == key:
                page.pack(fill="both", expand=True, padx=14, pady=(10, 12))
                self.tab_btns[k].set_active(True)
            else:
                page.pack_forget()
                self.tab_btns[k].set_active(False)

    def _build_header(self) -> None:
        hdr = tk.Frame(self, bg=HEADER_BG, height=62)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        tk.Frame(hdr, bg=ACCENT, width=6).pack(side="left", fill="y")

        title = tk.Frame(hdr, bg=HEADER_BG)
        title.pack(side="left", padx=(16, 0), pady=10)
        tk.Label(title, text="ngrok", font=FONT_TITLE, bg=HEADER_BG, fg="#ffffff").pack(side="left")
        tk.Label(title, text="快速配置与映射工具", font=("Microsoft YaHei UI", 11),
                 bg=HEADER_BG, fg="#9aa4b2").pack(side="left", padx=(12, 0))

        right = tk.Frame(hdr, bg=HEADER_BG)
        right.pack(side="right", padx=16)
        self.status_dot = tk.Label(right, text="●", fg=WARN, bg=HEADER_BG,
                                   font=("Segoe UI", 12))
        self.status_dot.pack(side="left")
        self.top_status = tk.Label(right, text="正在检测 ngrok …", bg=HEADER_BG,
                                   fg="#c9d1d8", font=FONT)
        self.top_status.pack(side="left", padx=(8, 12))
        ttk.Button(right, text="重新检测", style="Dark.TButton",
                   command=self._detect_ngrok).pack(side="right")

    def _build_statusbar(self) -> None:
        sb = tk.Frame(self, bg=BG, height=26)
        sb.pack(fill="x", side="bottom")
        self.sb_left = tk.Label(sb, text="提示：隧道列表上点右键可快速 启动/停止/删除/复制地址；双击复制公网地址",
                                bg=BG, fg=MUTED, font=FONT_SMALL, anchor="w")
        self.sb_left.pack(side="left", padx=14)
        self.sb_right = tk.Label(sb, text="", bg=BG, fg=MUTED, font=FONT_SMALL)
        self.sb_right.pack(side="right", padx=14)

    def _build_config_tab(self) -> None:
        parent = self.tab_config
        tip = tk.Frame(parent, bg=BG)
        tip.pack(fill="x", pady=(0, 10))
        tk.Frame(tip, bg=ACCENT, width=14, height=14).pack(side="left")
        tk.Label(tip, text="使用流程：1 设置 authtoken  →  2 在「隧道映射」添加并启动隧道  →  3 复制公网地址访问",
                 bg=BG, fg=MUTED, font=FONT).pack(side="left", padx=(8, 0))

        # ----- 卡片1：ngrok 程序路径 -----
        card = self._card(parent)
        card.pack(fill="x", pady=(0, 10))
        self._section_header(card, "ngrok 程序")
        body = tk.Frame(card, bg=PANEL)
        body.pack(fill="x", padx=14, pady=(0, 12))
        self.var_ngrok_path = tk.StringVar()
        self._entry(body, self.var_ngrok_path, width=46).pack(side="left", fill="x", expand=True)
        ttk.Button(body, text="浏览…", command=self._browse_ngrok).pack(side="left", padx=(8, 0))
        ttk.Button(body, text="检测", command=self._detect_ngrok).pack(side="left", padx=(8, 0))

        info = tk.Frame(card, bg=PANEL)
        info.pack(fill="x", padx=14, pady=(0, 12))
        self.var_ngrok_ver = tk.StringVar(value="—")
        tk.Label(info, textvariable=self.var_ngrok_ver, bg=PANEL, fg=MUTED).pack(side="left")
        tk.Label(info, text="   |   ", bg=PANEL, fg=BORDER).pack(side="left")
        self.var_config_path = tk.StringVar(value="—")
        tk.Label(info, textvariable=self.var_config_path, bg=PANEL, fg=MUTED).pack(
            side="left", padx=(0, 12))
        self.var_auth_status = tk.StringVar(value="—")
        self.var_auth_status_label = tk.Label(info, textvariable=self.var_auth_status, bg=PANEL)
        self.var_auth_status_label.pack(side="left")

        # ----- 卡片2：Authtoken -----
        card2 = self._card(parent)
        card2.pack(fill="x", pady=(0, 10))
        self._section_header(card2, "Authtoken（账户密钥）")
        body2 = tk.Frame(card2, bg=PANEL)
        body2.pack(fill="x", padx=14, pady=(0, 4))
        self.var_token = tk.StringVar()
        self._entry(body2, self.var_token, width=30, show="●").pack(side="left", fill="x", expand=True)
        ttk.Button(body2, text="粘贴", command=self._paste_token).pack(side="left", padx=(8, 0))
        ttk.Button(body2, text="保存到 ngrok", style="Accent.TButton",
                   command=self._save_token).pack(side="left", padx=(8, 0))
        tk.Label(card2, text="与官方命令 ngrok config add-authtoken 完全等价，仅写入本地配置文件",
                 bg=PANEL, fg=MUTED, font=FONT_SMALL).pack(anchor="w", padx=14, pady=(6, 12))

        # ----- 卡片3：检查与下载 -----
        card3 = self._card(parent)
        card3.pack(fill="x")
        self._section_header(card3, "配置检查与下载")
        body3a = tk.Frame(card3, bg=PANEL)
        body3a.pack(fill="x", padx=14, pady=(0, 4))
        ttk.Button(body3a, text="检查配置", command=self._check_config).pack(side="left")
        self.var_check_result = tk.StringVar(value="")
        self.var_check_result_label = tk.Label(body3a, textvariable=self.var_check_result,
                                               bg=PANEL, fg=MUTED)
        self.var_check_result_label.pack(side="left", padx=(12, 0))

        body3b = tk.Frame(card3, bg=PANEL)
        body3b.pack(fill="x", padx=14, pady=(0, 12))
        self.btn_download = ttk.Button(body3b, text="自动下载 ngrok", command=self._download_ngrok)
        self.btn_download.pack(side="left")
        ttk.Button(body3b, text="打开下载页面",
                   command=lambda: webbrowser.open(NGROK_DOWNLOAD_PAGE)).pack(side="left", padx=(8, 0))
        self.pb = ttk.Progressbar(body3b, mode="indeterminate", length=150)
        self.pb.pack(side="left", padx=(14, 6))
        self.var_dl_status = tk.StringVar(value="下载到本工具目录")
        tk.Label(body3b, textvariable=self.var_dl_status, bg=PANEL, fg=MUTED,
                 font=FONT_SMALL).pack(side="left")

    def _build_tunnel_tab(self) -> None:
        parent = self.tab_tunnel

        # ----- 新建隧道表单 -----
        form = self._card(parent)
        form.pack(fill="x", pady=(0, 8))
        self._section_header(form, "新建隧道")

        self.var_tname = tk.StringVar()
        self.var_proto = tk.StringVar(value="http")
        self.var_local = tk.StringVar(value="8080")
        self.var_subdomain = tk.StringVar()
        self.var_domain = tk.StringVar()
        self.var_region = tk.StringVar(value="默认")
        self.var_bauth = tk.StringVar()

        grid = tk.Frame(form, bg=PANEL)
        grid.pack(fill="x", padx=14, pady=(0, 4))
        labels = ["名称(可选)", "协议", "本地端口/地址", "子域名(可选)", "区域"]
        for i, txt in enumerate(labels):
            self._label(grid, txt, "muted").grid(row=0, column=i, sticky="w",
                                                 padx=(0 if i == 0 else 6, 0))
        self._entry(grid, self.var_tname, 12).grid(row=1, column=0, sticky="we", pady=(4, 0))
        ttk.Combobox(grid, textvariable=self.var_proto, values=PROTOCOLS,
                     state="readonly", width=8).grid(row=1, column=1, sticky="we",
                                                     padx=6, pady=(4, 0))
        self._entry(grid, self.var_local, 12).grid(row=1, column=2, sticky="we",
                                                   padx=6, pady=(4, 0))
        self._entry(grid, self.var_subdomain, 12).grid(row=1, column=3, sticky="we",
                                                       padx=6, pady=(4, 0))
        ttk.Combobox(grid, textvariable=self.var_region, values=NGROK_REGIONS,
                     state="readonly", width=8).grid(row=1, column=4, sticky="we",
                                                     padx=6, pady=(4, 0))
        for c in range(5):
            grid.columnconfigure(c, weight=1)

        grid2 = tk.Frame(form, bg=PANEL)
        grid2.pack(fill="x", padx=14, pady=(0, 12))
        self._label(grid2, "域名/远端地址(可选)", "muted").grid(row=0, column=0, sticky="w")
        self._label(grid2, "Basic Auth 用户名:密码(可选)", "muted").grid(
            row=0, column=1, sticky="w", padx=(12, 0))
        self._entry(grid2, self.var_domain, 16).grid(row=1, column=0, sticky="we", pady=(4, 0))
        self._entry(grid2, self.var_bauth, 16).grid(row=1, column=1, sticky="we",
                                                    padx=(12, 0), pady=(4, 0))
        grid2.columnconfigure(0, weight=1)
        grid2.columnconfigure(1, weight=1)
        ttk.Button(form, text="＋ 添加到列表", style="Accent.TButton",
                   command=self._add_tunnel).pack(anchor="e", padx=14, pady=(0, 12))

        # ----- 隧道列表 -----
        list_frame = self._card(parent)
        list_frame.pack(fill="both", expand=True)

        toolbar = tk.Frame(list_frame, bg=PANEL)
        toolbar.pack(fill="x", padx=10, pady=(8, 6))
        for text, cmd in (("启动所选", self._start_selected), ("停止所选", self._stop_selected),
                          ("删除所选", self._delete_selected), ("启动全部", self._start_all),
                          ("停止全部", self._stop_all), ("复制地址", self._copy_url),
                          ("打开地址", self._open_url), ("仪表盘", self._open_dashboard)):
            ttk.Button(toolbar, text=text, command=cmd).pack(side="left", padx=(0, 6))
        ttk.Button(toolbar, text="刷新", command=self._update_tunnel_table).pack(side="right")

        tree_frame = tk.Frame(list_frame, bg=PANEL)
        tree_frame.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self.tree = ttk.Treeview(tree_frame, columns=COLS, show="headings", height=7)
        headings = {"name": "名称", "proto": "协议", "local": "本地地址", "target": "域名/子域",
                    "status": "状态", "public": "公网地址", "req": "请求数",
                    "api": "API端口", "pid": "PID"}
        widths = {"name": 120, "proto": 58, "local": 95, "target": 128, "status": 66,
                  "public": 236, "req": 64, "api": 66, "pid": 66}
        for c in COLS:
            self.tree.heading(c, text=headings[c])
            self.tree.column(c, width=widths[c], stretch=(c == "public"),
                             anchor="w" if c in ("name", "local", "target", "public") else "center")
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview,
                            style="Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.tree.tag_configure("running", foreground=OK)
        self.tree.tag_configure("starting", foreground=WARN)
        self.tree.tag_configure("error", foreground=ERR)
        self.tree.tag_configure("stopped", foreground=MUTED)
        self.tree.tag_configure("even", background="#ffffff")
        self.tree.tag_configure("odd", background="#f8f9fb")

        # 右键菜单 + 快捷键
        self.ctx = tk.Menu(self, tearoff=0, bg=PANEL, fg=FG, relief="flat", bd=0,
                           activebackground=ACCENT, activeforeground="white", font=FONT)
        for text, cmd in (("启动", self._start_selected), ("停止", self._stop_selected),
                          ("删除", self._delete_selected)):
            self.ctx.add_command(label=text, command=cmd)
        self.ctx.add_separator()
        for text, cmd in (("复制公网地址", self._copy_url), ("打开公网地址", self._open_url),
                          ("打开仪表盘", self._open_dashboard)):
            self.ctx.add_command(label=text, command=cmd)
        self.tree.bind("<Button-3>", self._show_context_menu)
        self.tree.bind("<Button-2>", self._show_context_menu)
        self.tree.bind("<Double-1>", lambda _e: self._copy_url())
        self.tree.bind("<Delete>", lambda _e: self._delete_selected())

        # ----- 运行日志 -----
        log_head = tk.Frame(parent, bg=BG)
        log_head.pack(fill="x", pady=(10, 4))
        tk.Frame(log_head, bg=ACCENT, width=4, height=14).pack(side="left")
        tk.Label(log_head, text="运行日志", font=FONT_BOLD, bg=BG, fg=FG).pack(
            side="left", padx=(8, 0))
        self.txt_log = scrolledtext.ScrolledText(
            parent, height=7, font=FONT_MONO, bg="#0f141a", fg="#c9d1d9",
            insertbackground="#c9d1d9", state="disabled", relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER)
        self.txt_log.pack(fill="both", expand=False)

    def _build_doc_tab(self) -> None:
        parent = self.tab_doc
        wrap = tk.Frame(parent, bg=BG)
        wrap.pack(fill="both", expand=True)
        txt = tk.Text(wrap, wrap="word", font=FONT, bg=PANEL, fg=FG, relief="flat", bd=0,
                      highlightthickness=1, highlightbackground=BORDER, padx=18, pady=14,
                      spacing1=2, spacing3=3)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=txt.yview,
                            style="Vertical.TScrollbar")
        txt.configure(yscrollcommand=vsb.set)
        txt.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        txt.tag_configure("h1", font=("Microsoft YaHei UI", 15, "bold"),
                          foreground=ACCENT, spacing3=8)
        txt.tag_configure("h2", font=FONT_BOLD, foreground=FG, spacing1=12, spacing3=4)
        txt.tag_configure("body", font=FONT, spacing1=2, spacing3=2)
        txt.tag_configure("code", font=("Consolas", 10), background="#f0f3f6",
                          foreground="#24292f", spacing1=4, spacing3=4)
        txt.tag_configure("bullet", font=FONT, lmargin1=18, lmargin2=30, spacing1=2, spacing3=4)
        for tag, text in DOC_SECTIONS:
            txt.insert("end", text, tag)
        txt.configure(state="disabled")

    # ============================ 线程与队列 ============================
    def _submit(self, func, on_done=None) -> None:
        q = self._result_queue

        def worker() -> None:
            try:
                res = func()
            except Exception as exc:  # noqa: BLE001
                res = ("error", str(exc))
            q.put((on_done, res))

        threading.Thread(target=worker, daemon=True).start()

    def _tick(self) -> None:
        try:
            while True:
                cb, res = self._result_queue.get_nowait()
                if cb:
                    try:
                        cb(res)
                    except Exception:  # noqa: BLE001
                        pass
        except queue.Empty:
            pass
        self._drain_log()
        self._update_counts()
        self._schedule_status_refresh()
        self.after(2000, self._tick)

    def _schedule_status_refresh(self) -> None:
        if self._refreshing or not self.mgr.tunnels:
            return
        self._refreshing = True

        def worker() -> None:
            try:
                self.mgr.refresh_status()
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._refreshing = False
                self._result_queue.put((self._update_tunnel_table, None))

        threading.Thread(target=worker, daemon=True).start()

    def _drain_log(self) -> None:
        lines = self.mgr.log_lines
        if self._log_seen >= len(lines):
            return
        self.txt_log.configure(state="normal")
        while self._log_seen < len(lines):
            self.txt_log.insert("end", lines[self._log_seen] + "\n")
            self._log_seen += 1
        # 防止日志无限增长
        if int(self.txt_log.index("end-1c").split(".")[0]) > self._log_max_lines:
            self.txt_log.delete("1.0", f"{self._log_max_lines // 2}.0")
        self.txt_log.configure(state="disabled")
        self.txt_log.see("end")

    def _update_counts(self) -> None:
        running = sum(1 for t in self.mgr.tunnels if t.status == "running")
        self.sb_right.config(text=f"隧道: {len(self.mgr.tunnels)}   运行中: {running}")

    def _on_close(self) -> None:
        """关闭窗口：先结束所有 ngrok 隧道，再保存配置。"""
        try:
            self.mgr.stop_all()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.mgr.save_tunnels()
        except Exception:  # noqa: BLE001
            pass
        self.destroy()

    def _on_exit(self) -> None:
        """解释器退出兜底（与 Job Object 双保险），杜绝 ngrok 残留后台。"""
        try:
            self.mgr.stop_all()
        except Exception:  # noqa: BLE001
            pass

    # ============================ 快速配置页 ============================
    def _browse_ngrok(self) -> None:
        path = filedialog.askopenfilename(
            title="选择 ngrok 可执行文件", parent=self,
            filetypes=[("ngrok 可执行文件", "ngrok.exe;ngrok"), ("所有文件", "*.*")])
        if path:
            self.var_ngrok_path.set(path)
            self.mgr.refresh_bin(path)
            self._refresh_ngrok_info()

    def _detect_ngrok(self) -> None:
        path = self.var_ngrok_path.get().strip()
        self.mgr.refresh_bin(path or None)
        if self.mgr.ngrok_bin:
            self.var_ngrok_path.set(self.mgr.ngrok_bin)
        self._refresh_ngrok_info()

    def _refresh_ngrok_info(self) -> None:
        if self.mgr.ngrok_bin:
            ver = self.mgr.version() or "未知"
            self.var_ngrok_ver.set(f"版本: {ver}")
            self.var_config_path.set(f"配置文件: {self.mgr.config_path()}")
            ok_auth = self.mgr.authtoken_configured()
            self.var_auth_status.set("authtoken 已配置" if ok_auth else "authtoken 未配置")
            self.var_auth_status_label.config(fg=OK if ok_auth else WARN)
            self.status_dot.config(fg=OK)
            self.top_status.config(text=f"ngrok 已就绪（{ver}）")
        else:
            self.var_ngrok_ver.set("版本: —")
            self.var_config_path.set("配置文件: 未检测到")
            self.var_auth_status.set("authtoken: —")
            self.status_dot.config(fg=WARN)
            self.top_status.config(text="未找到 ngrok，请指定程序路径或下载")

    def _paste_token(self) -> None:
        try:
            text = self.clipboard_get().strip()
        except Exception:  # noqa: BLE001
            messagebox.showinfo("提示", "剪贴板为空或无法读取", parent=self)
            return
        if text:
            self.var_token.set(text)

    def _save_token(self) -> None:
        token = self.var_token.get().strip()
        if not token:
            messagebox.showwarning("提示", "请先粘贴或输入 authtoken", parent=self)
            return
        self._submit(lambda: self.mgr.set_authtoken(token), self._on_token_saved)

    def _on_token_saved(self, res) -> None:
        ok, msg = res
        if ok:
            self.var_token.set("")
            self._refresh_ngrok_info()
            messagebox.showinfo("成功", msg, parent=self)
        else:
            messagebox.showerror("失败", msg, parent=self)

    def _check_config(self) -> None:
        self.var_check_result.set("正在检查…")
        self.var_check_result_label.config(fg=MUTED)
        self._submit(self.mgr.check_config, self._on_checked)

    def _on_checked(self, res) -> None:
        ok, msg = res
        self.var_check_result.set(("检查通过: " if ok else "检查失败: ") + msg)
        self.var_check_result_label.config(fg=OK if ok else ERR)

    def _download_ngrok(self) -> None:
        if self._downloading:
            return
        self._downloading = True
        self.btn_download.config(state="disabled")
        self.pb.start(12)
        self.var_dl_status.set("下载中…")
        dest = app_base_dir()

        def task():
            def progress(frac: float) -> None:
                self._result_queue.put((self._on_download_progress, frac))
            ok, msg = self.mgr.download_ngrok(dest, progress)
            return ok, msg

        self._submit(task, self._on_download_done)

    def _on_download_progress(self, frac) -> None:
        self.var_dl_status.set(f"下载中 {int(frac * 100)}%")

    def _on_download_done(self, res) -> None:
        ok, msg = res
        self.pb.stop()
        self._downloading = False
        self.btn_download.config(state="normal")
        if ok:
            self.var_ngrok_path.set(msg)
            self._refresh_ngrok_info()
            self.var_dl_status.set("下载完成")
            messagebox.showinfo("下载完成", f"ngrok 已就绪:\n{msg}", parent=self)
        else:
            self.var_dl_status.set("下载失败")
            messagebox.showerror("下载失败",
                                 f"{msg}\n\n可点击「打开下载页面」手动下载后，再在「浏览…」中选择。",
                                 parent=self)

    # ============================ 隧道映射页 ============================
    def _add_tunnel(self) -> None:
        local = self.var_local.get().strip()
        if not local:
            messagebox.showwarning("提示", "请输入本地端口或地址，例如 8080 或 127.0.0.1:3000",
                                   parent=self)
            return
        t = self.mgr.add_tunnel(
            name=self.var_tname.get().strip(),
            protocol=self.var_proto.get(),
            local_addr=local,
            subdomain=self.var_subdomain.get().strip(),
            domain=self.var_domain.get().strip(),
            region="" if self.var_region.get() == "默认" else self.var_region.get(),
            basic_auth=self.var_bauth.get().strip(),
        )
        self.var_tname.set("")
        self.var_local.set("8080")
        self.var_subdomain.set("")
        self.var_domain.set("")
        self.var_bauth.set("")
        self._update_tunnel_table()
        iid = f"t{t.uid}"
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)
        self.mgr.save_tunnels()

    def _selected_tunnels(self) -> list:
        rows = []
        for iid in self.tree.selection():
            for t in self.mgr.tunnels:
                if f"t{t.uid}" == iid:
                    rows.append(t)
                    break
        return rows

    def _start_selected(self) -> None:
        for t in self._selected_tunnels():
            self._submit(lambda t=t: self.mgr.start_tunnel(t), self._on_start_done)

    def _stop_selected(self) -> None:
        for t in self._selected_tunnels():
            self._submit(lambda t=t: self.mgr.stop_tunnel(t),
                         lambda _: self._update_tunnel_table())

    def _delete_selected(self) -> None:
        selected = self._selected_tunnels()
        if not selected:
            messagebox.showinfo("提示", "请先在列表中选择隧道", parent=self)
            return
        for t in selected:
            self._submit(lambda t=t: self.mgr.remove_tunnel(t),
                         lambda _: (self.mgr.save_tunnels(), self._update_tunnel_table()))

    def _start_all(self) -> None:
        for t in list(self.mgr.tunnels):
            self._submit(lambda t=t: self.mgr.start_tunnel(t), self._on_start_done)

    def _stop_all(self) -> None:
        self._submit(self.mgr.stop_all, lambda _: self._update_tunnel_table())

    def _on_start_done(self, res) -> None:
        try:
            ok, msg = res
        except (TypeError, ValueError):
            ok, msg = False, str(res)
        if not ok:
            messagebox.showwarning("启动失败", msg, parent=self)
        self._update_tunnel_table()

    def _show_context_menu(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
            self.tree.focus(iid)
        try:
            self.ctx.tk_popup(event.x_root, event.y_root)
        finally:
            self.ctx.grab_release()

    def _selected_or_running(self):
        sel = self._selected_tunnels()
        if sel:
            return sel[0]
        return next((t for t in self.mgr.tunnels if t.status == "running"), None)

    def _copy_url(self) -> None:
        t = self._selected_or_running()
        if t and t.public_url:
            self.clipboard_clear()
            self.clipboard_append(t.public_url)
            self.top_status.config(text=f"已复制公网地址: {t.public_url}")
        else:
            messagebox.showinfo("提示", "所选隧道暂无公网地址", parent=self)

    def _open_url(self) -> None:
        t = self._selected_or_running()
        if t and t.public_url:
            webbrowser.open(t.public_url)
        else:
            messagebox.showinfo("提示", "所选隧道暂无公网地址", parent=self)

    def _open_dashboard(self) -> None:
        t = next((x for x in self._selected_tunnels() if x.api_port), None)
        if t is None:
            t = next((x for x in self.mgr.tunnels if x.status == "running"), None)
        if t and t.api_port:
            webbrowser.open(f"http://127.0.0.1:{t.api_port}")
        else:
            messagebox.showinfo("提示", "没有运行中的隧道可打开仪表盘", parent=self)

    # -------------------- 表格更新（原地更新，保持选中与滚动） --------------------
    def _row_values(self, t) -> tuple:
        target = t.domain or t.subdomain or "-"
        status = STATUS_TEXT.get(t.status, t.status)
        public = t.public_url or (t.error if t.status == "error" else "-")
        return (t.name, t.protocol, t.local_addr, target, status, public,
                str(t.request_count), str(t.api_port or "-"), str(t.pid or "-"))

    def _update_tunnel_table(self, *_args) -> None:
        desired = [f"t{t.uid}" for t in self.mgr.tunnels]
        current = list(self.tree.get_children())

        if current != desired:
            # 结构变化（添加/删除）时才重建，重建后恢复选中
            sel = set(self.tree.selection()) & set(desired)
            self.tree.delete(*current)
            for i, t in enumerate(self.mgr.tunnels):
                iid = f"t{t.uid}"
                self.tree.insert("", "end", iid=iid,
                                 tags=(t.status, "even" if i % 2 == 0 else "odd"),
                                 values=self._row_values(t))
            for iid in sel:
                self.tree.selection_add(iid)
            return

        # 结构未变化：仅更新有变化的单元格
        for i, t in enumerate(self.mgr.tunnels):
            iid = f"t{t.uid}"
            values = self._row_values(t)
            old = self.tree.item(iid, "values")
            if old != values:
                for col, v in zip(COLS, values):
                    self.tree.set(iid, col, v)
            tags = (t.status, "even" if i % 2 == 0 else "odd")
            if self.tree.item(iid, "tags") != tags:
                self.tree.item(iid, tags=tags)


def main() -> None:
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
