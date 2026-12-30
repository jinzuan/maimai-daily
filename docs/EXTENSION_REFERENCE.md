# 接口与拓展参考（v0.1.5）

## 0. 设计愿景（先读）

目标有两条：**给麦麦一条自己的生活线** + **人格驱动的拓展底座**——不同麦麦的人设/环境/数值/周边不同，核心只做中间计算，上面还能挂第三方插件。**外部扩展也是插件**（接 VM 当电脑、控制电脑、玩游戏、做图、搞东西…），让生活线更贴这只机器人。完整愿景、实现边界与提案见 `docs/EXTENSION_BASE.md`。

当前（v0.1.5）真实可用的是本页列出的接口：`@Tool`、`LifeEngine/DailyService/WorldStore`、`ProviderRegistry`、observer/admin API；并已加入 PersonaProfile、Provider 扩展与 hook 接缝，通用 hook bus 仍在演进。做上层玩家插件时，遵守“单向依赖、独立 data_dir、只用公开接口、可卸载”的约定。


> 当前公开接口不是冻结的 SDK ABI；字段/工具签名以仓库代码为准。改扩展时优先走下面这些既有入口，不另建平行状态。

单目标下，`life_sleep_unread(action="skip")` 只结束本次补读提醒，不查询消息。之后仍可用 `samples`、`skim` 或 `read`。`sleep_review_resolved_at` 表示该次提醒已处理，不能据此判断模型是否读过消息或对外回复。

## 1. 插件入口与生命周期

- `plugin.py`：`DailyLifePlugin` 混入 `LifeToolsMixin/MemoryToolsMixin/WorldToolsMixin/CourseToolsMixin/HealthToolsMixin/PeopleToolsMixin/ProviderToolsMixin/SelfServiceToolsMixin/FoodToolsMixin` 与 watcher；`create_plugin()` 是出厂函数。
- 生命周期：`on_load()` → `_check_data_dir` → `ConfigCenter` → `_open_service` → `_ensure_watch_task` → `_restart_admin`；`on_unload()` 停后台/取消 watcher；`on_config_update(scope, config_data, version)` 更新后重读。
- 状态：`LifeState`（`maimai_daily/core.py`）是生活数值唯一真相；`WorldStore`（`world.py` + mixins）是场景/世界。`DailyService`（`service.py`）负责按日打开/保存/状态入口。
- `_data_dir()`：留空 → 插件目录 `data/`；相对路径相对**插件目录**；绝对路径必须通过 `data_safety.ensure_data_dir_safe`（新空目录或已有 `life_state/world_state/.maimai-daily-data`）。**不要绕过**。

## 2. `@Tool`：给模型加一个动作

在 `maimai_daily/tools_*.py` 的 mixin 里（参考 `tools_life.py` 的 `life_status`）：

```python
@Tool(
    "life_example",                       # 全局唯一，前端/LLM 通过它调用
    brief_description="一句话简介",
    detailed_description="参数、边界、失败语义；不要教模型编造结果。",
    parameters={"reason": {"type": "string", "description": "可选原因"}},
    timeout_ms=15000,
)
async def tool_life_example(self, reason: str = "", **kwargs: Any) -> dict[str, Any]:
    del kwargs
    if not self.config.plugin.enabled:   # 现有工具一致的关闭返回
        return {"success": False, "description": "disabled", "error": "插件已停用。"}
    if self._service is None:
        await self._open_service()       # 或按现有工具约定处理
    # ...调用 service/WorldStore...
    return {"success": True, "description": "ok", "content": "给模型看的结果"}
```

要点：方法在 mixin 上、基类已混入；不要在工具里直接 `sleep` 或发网络请求后不超时；返回 dict 包含 `success`；改变状态要有边界/校验；写入归 `data_dir`。`tools_*.py` 里 `@Tool` 当前共 40 个。

## 3. 核心状态 / 引擎扩展点

- `LifeState`：dataclass，日期、phase、活动、sleep、plans、精力/心情/压力/健康、饱腹/水分、营养储备、激素、认知脑区、伤害等。`LifeEngine.save()` 原子写 `life_state.json`；`LifeEngine.load()` 读；旧字段要 default 兼容。
- `LifeEngine`：`start_activity/finish_activity/abandon_activity`、`eat/drink/use_toilet`、`start_sleep/wake_up`、`add_nutrition`、`add_note`、`accept_request/decline_request`、`consume_next_thought`、`start_day`、`save/load`。
- `DailyService`：`open(...)`、`status()`、`save()`、`tick()`、`advance_needs(...)`、`start_day`、`eat`、`start_sleep`、`wake_up`、`record_food_nutrition`。新工具优先调它或 `LifeEngine`。
- 定时耦合入口：`needs.apply_time_drift(state, now, scene_effects=None, rng=None)`（会跑 `cognitive_drift`、`hormone_drift`、`drift_nutrition_reserves` 等）。加数值耦合先在 `nutrition_effects`/`_standard_drift`/`cognitive_status` 找既有模式；别在 watcher 里另做一份并行漂移。
- 事件/笔记：`engine._event(now, ...)`/`add_note` 写生活轨迹；`memory_log.MemoryLedger` 分级记忆。

## 4. WorldStore 扩展点

`maimai_daily/world.py` 的 `WorldStore` 混入：
`world_craft/travel/cooking/food_timing/location/object/catalog/avatar/rules/weather/health/people/food/medical/senses/equipment/condition/facilities/chores/economy/entry/environment/due/...`
- 构造：`WorldStore(path: Path, now: float)`；`save()` 原子写；损坏或不可读的世界档会中止加载并保留文件；世界数据在 `world_state.json`，不复制第二套。
- 场景/物件/植物/食物/医疗/经济等都有既有校验函数（`world_*.py`）。新增领域：新 mixin + 注册到 `WorldStore` 基类 + 更新世界指南；别绕过现有 `world_const` 的容量/ID 校验，别直接改 JSON。
- 修改世界数据后按既有代码路径保存；跨域调用（如营养→世界）要在 `needs` 或工具层显式做。
- `world_utils`/`world_const` 是通用规则；`world_guide.py`/`docs/WORLD_GUIDE.md` 要给模型说明新玩法。

## 5. 配置（三边必须同步）

新增/修改配置字段（例：`admin.observer_block_ips`）要同时改：
1. `plugin.py` 的对应 `*Section(PluginConfigBase)`（给 MaiBot 校验/配置模型）；
2. `maimai_daily/config.py` 的对应 dataclass（本地纯 Python 读取）；
3. `config.example.toml` 的同 section 字段。
`tests/test_public_package.py` 检查示例和配置默认值是否一致。`plugin.data_dir` 在运行期被 ConfigCenter 视为只读。
- 配置 key 的默认值要保守（危险功能默认 off）。新增 admin/secret 字段绝不写进 config.example 真值。
- `AdminSection`: `enabled/host/port/token/allow_lan/ai_enabled/ai_token/ai_write/observer_public/observer_block_ips/observer_host_key`。

## 6. 观察层 / 本机后台接口

`AdminServer(host, port, token, snapshot, ...)` 提供（默认仅回环，`allow_lan` 为 false 时拒绝非回环监听）：

| 路径 | 说明 / 鉴权 |
|---|---|
| `GET /` `/index.html` | 管理 dashboard HTML（可能随便看；写入靠 token） |
| `GET /api/health` | `{ok: true}`，无鉴权 |
| `GET /observer`、`/observer/` | 公开观察页（`observer_public` 或 admin Bearer；受下方 gate）；仅读 |
| `GET /api/observer/snapshot` | 观察层只读快照；同上 gate / observer_public |
| `GET /api/observer/metrics-history?hours&group&level` | 指标历史；同上 |
| `GET /api/snapshot` | 管理快照；`Authorization: Bearer <admin.token>` |
| `GET /api/ai/status` `/api/ai/logs` | AI token（`ai_token`）只读 |
| `GET/POST /api/config...` | 配置预览/应用/撤销，admin Bearer；不能改 `plugin.data_dir` |
| `GET/POST /api/admin/observer` | 观察公开开关；admin Bearer |
| `POST /api/ai/maintenance` | 维护操作（受 `ai_write` 限制） |
| `POST /api/observer/*` | 405 `observer_read_only` |

**观察层来源门禁（v0.1.0）**：`observer_block_ips` 里的源 IP（读 `X-Real-IP`，无反代时 `client_address`）没有有效 `maimai_daily_host` cookie 且不是 admin Bearer → `302 /observer-stopped.html`。宿主机用 `GET /observer?host_key=<配置中 observer_host_key>` → 303 + `Set-Cookie: maimai_daily_host=<sha256>; HttpOnly; SameSite=Lax`；其它 IP 访客照旧。反向代理必须可信地传 `X-Real-IP`，不要公开 admin 端口。详见 `docs/OBSERVER_ACCESS.md`。

## 7. Provider 扩展（外部体验/创作）

`maimai_daily/providers.py`（`runtime_checkable Protocol`）：
- `ExperienceProvider`: `id: str`；`async discover(query="", limit=5) -> list[Candidate]`；`async start(candidate_id) -> str`；`async poll(job_id) -> dict`（`status/result?/share_intent?`）；`async cancel(job_id) -> bool`。
- 可选 `CommentProvider.fetch_comments(candidate_id, cursor="", limit=5)`；`CreationProvider.create(prompt, style="")` / `poll_creation(job_id)`。
- 注册：`ProviderRegistry(enabled=..., allowed_ids=[...], blocklist=[...]); registry.register(provider)`（`plugin._prepare_provider_registry()` 现注册 `MockProvider`）。`providers.enabled` 默认 false；还受 `[access].plugin_allowlist/blacklist` 约束。
- provider id 不能为空；对外数据是不可信内容；不要把 Provider 原始文件/密钥写进状态；`life_provider` 工具是对外入口。
- 真正新 provider 需在 `_prepare_provider_registry` 加注册（或独立补充代码），并写清凭据从哪来（不要提交）。

## 8. 数值注册表（加营养 / 状态字段）

- 加营养字段：只在 `maimai_daily/nutrition.py` 的 `NUTRIENT_SPECS` 加一条 `NutrientSpec`（key,name,unit,group,reference,upper,reserve,decay_per_day,symptom）；`clean_nutrition`/report/储备/effects/观察页自动派生。预留 `decay_per_day=0`/`reserve=False` 如无储备。
- 加储备项会被 `RESERVE_SPECS/RESERVE_KEYS` 并列自动包含；`boost_nutrition_reserves` 按参考值给增益；`drift_nutrition_reserves` 按日衰减（每小时 6 位精度）。
- 加 `LifeState` 字段：注意旧存档 default、`LifeEngine.load` 读取、是否需要 `lifeprivacy` 白名单（默认不要暴露给模型）、observer 是否显示和隐私边界。
- 加 effect：现有 `nutrition_effects` 的 severity→ multipliers 已接 `needs._standard_drift`/`_mood_target`/`cognitive_status`/`cognitive_drift`/睡眠质量。新增耦合要管上下界/累计，避免无限叠加。
- 全量模拟：`scripts/nutrition_simulation_v035.py`（真实 LifeEngine 逐小时，690天 scen）；激素显示修复：`HORMONE_TAU.melatonin=2.5h`。

## 9. 外部（非开源）接口约定

详见 `docs/EXTERNAL_INTERFACES.md`：
- 虚拟机工具 `vm_status`、`vm_power(action=start|stop)`、`vm_exec`（由外部私有桥/插件提供，不随包）。
- Minecraft：`mc_session`/`mc_action`/`mc_achievements`；世界信号 `data_dir/minecraft_session.json`（`active, started_at, deadline_at, budget_minutes, intent`），主包只有 `mc_activity.py` 读取它。
- DSH：首版生成工具，**不是运行时依赖**，不调用 DSH 接口。
- Stellaris 可选副包（`extras/stellaris_bridge`，v0.2.1）：MaiBot 插件 + 宿主机网关。网关 HTTP：`GET /health`；Bearer：`GET /v1/tools`、`GET /v1/status`、`POST /v1/call {"name","arguments"}`、`POST /v1/control {"action":"start"|"stop"}`（自己开关；需 `--allow-write` 且插件 `allow_write=true`）。MaiBot 工具 `stellaris_status`/`stellaris_power`/`stellaris_tools`/`stellaris_read`/`stellaris_act`。`stellaris_power` 用 stl launch 开到 main_menu；stop 在局内先自动存档→退主菜单→关进程。可读老档、按 design key 选已有国家、用 stellaris_save_empire_design 自定义国家、new_game 或 save_game。它依赖 Yidhar stellaris-mcp（MIT）、非官方；详见 `extras/stellaris_bridge/README.md`。

## 10. 扩展验收清单

- [ ] 读 `tests/test_public_package.py`、`tests/test_public_reliability.py`、`tests/test_storage_guard.py`，保持长行0、函数≤120、plugin≤360。
- [ ] `python -m unittest discover -s tests -q`。
- [ ] `python -m compileall -q maimai_daily plugin.py`；docs 相对链接能解析；`WORLD_GUIDE` 镜像一致。
- [ ] 配置三边同步；新字段有文档；危险开关默认 false。
- [ ] 数据只写 `data_dir`；没有新 sqlite/外部路径；旧的 `data_dir` 守卫仍生效。
- [ ] 新工具描述明确边界/失败语义；没有未验证就写“已测试”。
- [ ] 改文档版本/STATUS/CHANGELOG 时同步；公开 Release 不重写已发布 tag（除非明确是发布前预改）。
- [ ] 外部私有接口没有被错误地当成开源依赖；没把 API key、IP、token 写进文档/例/日志。
