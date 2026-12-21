# Stellaris 桥工具副包（可选，MIT）

这是主插件之外的**可选桥接工具**，不随主包加载。默认**只读**；显式两边开放才可写。
需要：Windows + 正版 Stellaris（测试过 4.6.2）、[Yidhar/stellaris-mcp](https://github.com/Yidhar/stellaris-mcp)（MIT）与 `stl` 启动器。
本仓库**不包含游戏、Yidhar 代码、Node、账号或任何私有主机路径**。

## 1. 安装群星侧 MCP + stl

按 Yidhar 上游文档安装 stellaris-mcp（0.8.3 验证），用 `stl plugin install/enable` 启用，`stl status` 应显示 `stellaris-mcp on build ok`。
**必须 `stl launch` 启动**（Steam / Paradox Launcher 直接开不会注入 DLL）；`stl launch` 日志出现 `plugin stellaris-mcp: loaded` 才完成。
游戏到 main_menu 后，`stellaris_get_status` 应可读。

## 2. 宿主机 HTTP 网关

`host_gateway/` 是标准库写的回环 HTTP 封装（Yidhar MCP 是 stdio）。在宿主机（与游戏同一个 Windows 用户）：

```powershell
$env:STELLARIS_BRIDGE_TOKEN = "<自己生成一段随机token>"
python host_gateway\stellaris_http_gateway.py --port 18999
```

默认只读（`mode=read_only`）。要开放写操作，需要再加 `--allow-write`（`mode=write`）。
`stellaris_screenshot.ps1` 与网关同目录供 `/v1/shot` 截图（仅游戏客户区）。
如果 MaiBot 在 Docker 内，`127.0.0.1` 到不了宿主：请设网关 `--host 0.0.0.0`（只在内网/做好防火墙）或用隧道，并把插件 `gateway_url` 改成可达地址。

## 3. 装插件

复制 `suda_stellaris_bridge/` 到 MaiBot 插件目录，`config.example.toml` → `config.toml`：
- `gateway_url`：网关地址（默认 `http://127.0.0.1:18999`）
- `token_file`：**只写本地**的 token 文本路径（相对=插件目录；已 `.gitignore`）
- `allow_write`：默认 `false`。要与网关 `--allow-write` 同时开，写工具才可用。
- `timeout_seconds`：默认45（新游戏可能更久）。

## 4. 工具

- `stellaris_status`：当前画面（main_menu / in_game 等）；没开时会有 Named Pipe 错误与 start 提示。
- `stellaris_power(action="start"|"stop")`：**v0.2.1 新增：自己开关群星**。start 走 stl launch 等 main_menu（不常驻）；stop 在局内会先存档 `auto_close_时间`→回主菜单→关闭 stellaris.exe；没开返回 already_stopped。
- `stellaris_tools(query)`：列出 Yidhar 的 127 个工具名+简介
- `stellaris_read(tool, arguments, max_chars)`：**永远只读**（`stellaris_get_* / list_* / find_*`）
- `stellaris_act(tool, arguments, max_chars)`：仅 `allow_write=true` + 网关写模式时可用；按工具名调用写操作。
  例如 `stellaris_set_paused {"paused":true}`、`stellaris_run_until {"days":1}`、`stellaris_new_game {"empire":"random","galaxy":{"template":"tiny"}}`。
  写操作会改变游戏（包括新局/读档/存档）；工具描述要求“经用户同意才开新局/读档/存档”。

## 配置例子

见 `suda_stellaris_bridge/config.example.toml`。`token.txt` 与 `config.toml` **不要提交**。

## 验证（公开前的内部环境）

- 打开游戏到 main_menu：`stellaris_status` 返回 `screen: main_menu`。
- 写模式验证：`stellaris_new_game` tiny/random → in_game（2200.01.01）；`stellaris_set_paused` false/true 都 success，留在暂停新局。
- 只读模式（默认）会对写工具返回 403 `tool_not_allowed`；插件侧在 allow_write=false 时返回 `write_disabled`。

## 许可 / 上游

本副包代码 MIT（同主仓库）。Yidhar stellaris-mcp 是 MIT，**非官方**、与 Paradox Interactive 无关联。
`stable` 的 Yidhar 工具/版本变化可能改变工具名；我们验证的是 0.8.3 / 127 tools。

## 5. 自己开关与游玩（v0.2.1）

群星不需要常驻。麦麦想玩时自己开、走前自己存并关：

1. `stellaris_power(action="start")` → 约30秒到 main_menu；`stellaris_status` 报 Named Pipe 只是没开。
2. 想读老档：`stellaris_read(tool="stellaris_list_saves")` → `stellaris_act(tool="stellaris_load_game", arguments="{}")`（默认最新；被拒就指定 campaign/file 换一个）。旧版本/DLC存档可能被游戏拒绝。
3. 想开新局 / 选已有国家：`stellaris_read(tool="stellaris_list_empire_designs")` 查 key → `stellaris_act(tool="stellaris_new_game", arguments="{\"empire\":\"<key>\"}")`；或 `empire:"random"`。
4. 想自定义国家：`stellaris_act(tool="stellaris_save_empire_design", ...)`（可先 `validate_only:true`）→ new_game 传这个 design key。`stellaris_get_new_game_options` 看星系设置。
5. **走前存档**：随时 `stellaris_act(tool="stellaris_save_game", arguments="{}")`；或直接 `stellaris_power(action="stop")`（局内自动存档 `auto_close_YYYYmmdd_HHMMSS` → 主菜单 → 关进程）。
6. 网关新端点：`POST /v1/control {"action":"start"|"stop"}`（Bearer token；需 `--allow-write`）。
