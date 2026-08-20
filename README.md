# ngrok 快速配置与映射工具

<img src="icons/app.png" width="90" align="right" alt="ngrok 快速配置与映射工具 logo"/>

一个基于 Python + tkinter 的 Windows 桌面小工具，用图形界面代替 ngrok 命令行：
**一键配置 authtoken、可视化创建 / 启动 / 停止隧道、实时查看公网地址**，并内置内网穿透原理说明。

- 纯 Python 标准库实现，源码零第三方依赖
- 可打包为单文件 exe，**内置 ngrok 可执行文件**，开箱即用
- 隧道配置持久化，重启自动恢复；关闭程序不留后台进程

## 功能特性

| 模块 | 说明 |
| --- | --- |
| 快速配置 | 粘贴 authtoken 一键保存（等价 `ngrok config add-authtoken`）、检查配置、自动检测 / 下载 ngrok |
| 隧道映射 | 图形化添加 http / https / tcp / tls 隧道，启动 / 停止 / 删除单个或全部 |
| 实时状态 | 每 2 秒轮询本地管理 API + ngrok 日志兜底解析（双保险），原地刷新 公网地址 / 请求数 / PID，选中与滚动位置不丢失 |
| 右键菜单 | 启动 / 停止 / 删除 / 复制地址 / 打开地址 / 仪表盘；双击行复制公网地址，Delete 键删除 |
| 映射原理 | 内置内网穿透原理与一次请求完整链路的图文说明 |
| 持久化 | 隧道定义自动保存到 `tunnels.json`，下次启动自动载入 |
| 干净退出 | 关闭程序自动结束全部隧道；程序异常退出由 Windows Job Object 兜底清理，不留后台 ngrok 进程 |

## 界面预览

> 三个页签，从左到右：快速配置 → 隧道映射 → 映射原理。

| 快速配置 | 隧道映射 | 映射原理 |
| --- | --- | --- |
| ![快速配置](docs/img/01-quick-config.png) | ![隧道映射](docs/img/02-tunnels.png) | ![映射原理](docs/img/03-principles.png) |

## 快速开始

### 方式一：使用打包好的 exe（推荐）

从 [GitHub Releases](https://github.com/xultral/ngrok-manager/releases) 下载 `ngrok-ui-v1.2.1-windows-x64.zip`，解压后双击 `ngrok-ui.exe`：

1. **快速配置**：粘贴 authtoken（在 ngrok 控制台 https://dashboard.ngrok.com/get-started/your-authtoken 获取），点「保存到 ngrok」
2. **隧道映射**：填写 名称 / 协议 / 本地端口 / 子域名 / 区域，点「＋ 添加到列表」，选中后点「启动所选」
3. 公网地址出现后点「复制地址」，发给别人即可访问你的本地服务

> 首次运行会自动把内置的 `ngrok.exe` 释放到 exe 同目录；若放在只读目录则释放到 `%USERPROFILE%\.ngrok-ui`。
> 机器上已安装 ngrok 时会优先复用，不会覆盖。

### 方式二：源码运行

```bash
python app.py
```

需要 Python 3.8+（自带 tkinter）。把 `ngrok.exe` 放在本目录或加入 PATH 即可。

## 界面说明

- **顶部深色栏**：ngrok 状态 / 版本 / authtoken 状态，右侧「重新检测」
- **胶囊页签**：快速配置 / 隧道映射 / 映射原理
- **底部状态栏**：隧道总数 / 运行中数量，以及操作提示
- **运行日志**：实时展示每个 ngrok 进程输出，便于排查 402 / 429 等错误

### 隧道参数说明

| 字段 | 对应 ngrok 参数 | 说明 |
| --- | --- | --- |
| 名称 | `--name` | 隧道标识（留空自动生成） |
| 协议 | `http / https / tcp / tls` | 隧道类型 |
| 本地端口/地址 | 位置参数 | 如 `8080` 或 `127.0.0.1:3000` |
| 子域名 | `--subdomain` | http/https/tls 可用（免费版可能受限） |
| 域名/远端地址 | `--domain` / tcp 时 `--remote-addr` | 自定义域名 / TCP 远端地址 |
| 区域 | `--region` | us / eu / ap / au / sa / jp / in |
| Basic Auth | `--basic-auth` | `用户名:密码`（http/https/tls） |

## ngrok 映射原理

### 为什么要“穿透”

电脑通常在 NAT / 路由器 / 防火墙后面，没有公网 IP，外网无法主动连入。
ngrok 让本地客户端**主动**向外连接 ngrok 云服务器并保持一条长连接，从而建立“隧道”。

### 一次完整请求的映射流程

```
访问者浏览器
    │  HTTPS 请求  https://xxx.ngrok-free.app
    ▼
ngrok 边缘节点（公网，全球多节点）
    │  ① 经“已建立的长连接隧道”转发
    ▼
你本地的 ngrok 客户端（ngrok.exe）
    │  ② 转发到本地端口，如 127.0.0.1:8080
    ▼
你的本地服务（Web / 数据库 / 任意 TCP 服务）
    │  ③ 响应按原路返回
    ▼
访问者浏览器看到结果
```

### 关键概念

- **反向连接**：本地主动连出，无需公网 IP、无需路由器端口映射
- **长连接 + 多路复用**：本地与云端仅一条持久 TCP 连接，公网请求在这条连接上复用传输
- **authtoken**：识别账户、分配隧道配额、绑定自定义域名，保存在本地 `ngrok.yml`
- **本地管理 API**：ngrok 客户端监听 `127.0.0.1:4040`（`web_addr` 可改），提供 `/api/tunnels`、`/api/requests/http`、`/api/status` 等接口；本工具为每个隧道分配独立端口，互不冲突
- **免费版限制**：自定义域名、同时隧道数受套餐限制；日志中 402 / 429 即配额 / 权限问题

## 打包构建（从源码生成 exe）

```bash
# 安装 PyInstaller
pip install pyinstaller

# 一键打包（Windows PowerShell）
powershell -ExecutionPolicy Bypass -File build.ps1
```

产物：`dist/ngrok-ui.exe`（单文件、无控制台、内置 ngrok 与应用图标）。

> 某些杀毒软件可能误报 PyInstaller 打包程序，可添加信任或从源码自行构建。

## 目录结构

```
ngrok-client/
├── app.py              # 图形界面入口（python app.py）
├── ngrok_manager.py    # 核心逻辑：查找/释放 ngrok、authtoken、隧道启停、状态轮询
├── ngrok.exe           # ngrok 可执行文件（构建时内置进 exe）
├── icons/
│   ├── app.ico         # 多尺寸应用图标（exe / 窗口 / 任务栏）
│   └── app.png         # 256px 图标（README / 界面）
├── docs/img/           # 界面演示截图
├── build.ps1           # 一键打包脚本
├── ngrok-ui.spec       # PyInstaller 构建配置
├── tunnels.json        # 运行时自动生成：隧道配置持久化
└── README.md
```

## 常见问题

- **提示“未找到 ngrok”**：首次运行会自动释放内置 ngrok；也可手动放一个 `ngrok.exe` 到程序目录，或点「浏览…」指定
- **隧道启动后没有公网地址**：查看「运行日志」；402 / 429 一般是免费版配额或 authtoken 未配置
- **自定义子域名无效**：免费版一般无法绑定固定子域名 / 域名，需付费套餐
- **关闭程序后映射还在**：正常关闭会结束全部隧道；直接结束进程时 Job Object 也会兜底清理

## License

[MIT](LICENSE)


