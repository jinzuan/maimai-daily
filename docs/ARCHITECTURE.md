# 架构（公开快照）

> 目标：**给麦麦一条自己的生活线** + **人格驱动的拓展底座**——不同麦麦不同环境/数值/周边，核心只做中间计算，上层可再挂插件（VM 当电脑/控制电脑/游戏/做图…也是插件）。愿景/已实现边界/提案见 `docs/EXTENSION_BASE.md`。

- **`plugin.py`**：MaiBot 适配壳。读取 `PluginSection` 配置，创建 `DailyService` / watcher，挂 28 个 `@Tool`。
- **`maimai_daily/service.py`**：`DailyService` 组合服务（送时、状态、工具用）。
- **`maimai_daily/core.py` + `needs.py` + `cognition.py` + `horomones.py` 等**：
  - `LifeState` 是生活数值唯一状态（精力、心情、压力、健康、饱腹、水分、睡眠、营养储备等）；
  - `LifeEngine` 管事件、活动、睡眠、吃/喝/排便和纯函数漂移；`needs.apply_time_drift` 是定时耦合入口。
- **`world*.py` + `WorldStore`**：世界事实和历史（场景、物件、植物、设施、环境、经济、烹饪、医疗），与生活线分开存放。
- **`tools_*.py`**：模型可调用工具，按领域拆分；`@Tool` 参数由模型传入，结果返回 `content`。
- **`watcher.py`**：纯代码定时提醒/到期提示，不在 tick 里直接调模型；主动提醒仅在状态跳变/到期触发。
- **`observer_ui.py` / `admin_server.py`**：只读观察层与本地管理台（默认关闭；启用需自己的 token）。
- **`memory_log.py` + summary 工具**：日/月/年/长期记忆，按字数预算压缩。
- **`nutrition.py`**：单一 `NutrientSpec` 注册表驱动营养字段/参考/储备/effects/UI；30 多个字段与 20 项储备。参考值只是软模拟。
- **文件**：`data_dir/life_state.json`、`world.json`、记忆、历史等；全部运行数据默认不入库。外部 MC 信号是同目录 `minecraft_session.json`（可选）。

## 数据流（简化）

1. watcher 每几十秒跑一次：到期提示、时间漂移、环境同步（若启用外部环境）。
2. 模型的工具调用改变 `LifeState` / `WorldStore`；工具方法返回摘要/错误。
3. 定时切片应用耦合：营养储备→精力/心情/健康恢复/认知/睡眠；环境→压力/心情；等等。
4. 观察页只读读取 service 的 status/snapshot；不能写状态。

**所有生理/营养/心理数值都是虚构模拟，不是医疗器械或诊断。**
