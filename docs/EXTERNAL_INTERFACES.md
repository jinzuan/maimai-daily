# 非开源外部接口（不随本包）

> 可选外部软件（VM/Blender/Godot/MCP等）需要自备：先看 [OPTIONAL_COMPONENTS.md](OPTIONAL_COMPONENTS.md) 的**先询问用户、确认后再从官方渠道拉取**规则与安装配置清单。

这里列出的能力**没有随包附带**；你可以用别的插件/桥实现同名工具，或完全不接。
主包只认“存在/出现某工具”和少量数据文件，不依赖某个私有服务的代码或密钥。

## 虚拟机 / 小电脑

由私有外部桥提供（**未包含**）：
`vm_status`（状态）、`vm_power(action=start|stop)`（唤醒/保存休眠）、`vm_exec`（在沙箱内执行）等。
主包只在 `docs/WORLD_GUIDE.md` 文本里提示模型可用；没有这个工具时，模型不应假装用。
如果你有类似工具，用同名即可；状态/超时语义由实现者保证。

## Minecraft

外部桥提供（**未包含**）：`mc_session start minutes=N` / `stop`、`mc_action ...`、`mc_achievements`。
主包包含 `maimai_daily/mc_activity.py`，只读 `<data_dir>/minecraft_session.json` 并同步生活线活动。信号约定：

```json
{"active": true, "started_at": 0.0, "deadline_at": 0.0, "budget_minutes": 30, "intent": "挖点木头"}
```

`started_at`/`deadline_at` 是 epoch 秒；`active=false` 时同步结束活动。文件不存在/坏 JSON 时忽略，不影响主包。

## Stellaris / 群星（可选副包已附）

见 `extras/stellaris_bridge/README.md`。它仍是**可选**的：需要 Windows + 正版游戏 + Yidhar `stellaris-mcp`（MIT）+ `stl` 启动器。
主包不含游戏/MCP/账号。专有依赖和网关仅是桥接工具，不随主包运行。

## DSH / DeepSeek Harness

DSH 是首版生成工具，**不是运行时依赖**；本插件不调用 DSH 服务或接口。运行只需要 MaiBot 的 Plugin SDK 与模型配置。
当然，MaiBot 本身可以通过它的适配器接不同的 LLM。

## 其他宿主依赖

- `maibot_sdk`：MaiBot 插件 SDK（宿主提供，不在此包内）。
- `[llm] mode=inherit_host`：使用 MaiBot 自己的模型配置；`custom` 走你填的 OpenAI-compatible 接口。
- `[world] weather_enabled`：可选请求 Open-Meteo 公共天气 API；不启用则无网络天气请求。
- 无其他 runtime 第三方库（Python 标准库 + 宿主 SDK）。
