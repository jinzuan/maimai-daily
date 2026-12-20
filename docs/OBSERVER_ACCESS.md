# 观察层访问门（v0.1.0）

目标：**宿主机能看，只挡同出口的机器人（酸球）**；访问规则在插件里，nginx 只负责可信转发。

## 规则

`AdminServer` 保护 `/observer`、`/observer/`、`/api/observer/snapshot`、`/api/observer/metrics-history`（同一端口上的页面+API 两个界面）：

- `admin.observer_block_ips`：需要额外验证的来源 IP 列表（如服务器出口 IP、容器内网 IP；部署时填）。留空=关闭来源门禁。
- `admin.observer_host_key`：宿主机解锁 key。用被拦来源访问 `/observer?host_key=<key>` → 303 + `Set-Cookie: maimai_daily_host=<sha256>; Path=/; HttpOnly; SameSite=Lax; Max-Age=1年`，然后重定向 `/observer`；带这个 cookie 即使源 IP 在 block 名单里也放行。
- 被 block 的 IP、无有效 cookie、且不是 admin Bearer → 302 `/observer-stopped.html`（假停服页）。
- 其它 IP 的访客照旧（由原有 `observer_public` 控制是否匿名公开）。
- `admin.token` 的 `Authorization: Bearer` 不受来源门禁影响（运维入口）。
- 无 X-Real-IP 时退回 TCP 对端地址；**nginx 必须** `proxy_set_header X-Real-IP $remote_addr;` 并移除旧的 `if ($remote_addr = server_ip) return 302`（否则会连宿主机一起挡）。

## 为什么加

v0.31 的 nginx 规则按“服务器出口 IP”一刀切，连服务器宿主机访问公网 `/observer` 也被302。现在改成插件内门禁+host cookie：宿主机用带 key 的链接解锁一次，粘住 cookie 即可；酸球同 IP 但没 cookie 被挡。其它公网访客不受影响。

## 运维注意

- key 在 `config.toml` 的 `[admin]`，**不要**提交。泄露后换 key 并重启；旧 cookie 自动失效（cookie 是 hash(key)）。
- 不要把 admin 端口直接暴露公网；只让 nginx 访问，否则可信 `X-Real-IP` 可被伪造。
- 若服务器出口 IP 变了，同步更新 `observer_block_ips`。
- 这不是身份认证替代；是按网络来源+宿主 cookie 的实用门槛。
