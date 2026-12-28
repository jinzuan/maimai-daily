# 架构（v0.27 审查版）

> 目标：**给麦麦一条自己的生活线** + **人格驱动的拓展底座**——不同麦麦不同环境/数值/周边，核心只做中间计算，上层可再挂插件（VM 当电脑/控制电脑/游戏/做图…也是插件）。愿景/已实现边界/提案见 `docs/EXTENSION_BASE.md`。

> 本文记录 2026-12-20 的架构。当前公开版的变动详见 [版本记录](../CHANGELOG.md)。
> 时点扫描：79 个生产 py（plugin + maimai_daily）/ **18,053 行** / 79 类 / 821 函数 / **29 个 @Tool**；
> 94 测试文件 / **511 tests OK**。硬门：plugin≤360、world≤200、tools_world≤730、broad except≤16、
> 长行 0、函数≤120。数字是快照，不要把它当永久承诺。

## 1. 顶层数据流

```mermaid
flowchart TD
  HOST["plugin.py · DailyLifePlugin"] --> WATCH["watcher 30s"]
  HOST --> SVC["DailyService · LifeEngine/LifeState"]
  HOST --> TOOLS["29 @Tool：life_* / life_course / life_lesson / life_food / life_world"]
  HOST --> ADMIN["AdminServer / observer"]
  WATCH --> SVC
  WATCH --> WORLD["WorldStore world_state.json (16 mixin + helpers)"]
  WATCH --> DUE["schedule.due_hints / world_due / courses.due_obligations"]
  SVC --> MEM["MemoryLedger memory.json"]
  SVC --> NEEDS["needs.apply_time_drift → hormones/cognition/fitness/vitals"]
  TOOLS --> SVC
  TOOLS --> WORLD
  TOOLS --> COURSES["courses/lessons/exams ↔ LifeState.course_progress"]
  WORLD --> ENV["world_environment ↔ world_facilities"]
  ENV --> NEEDS
  ADMIN --> SNAPSHOT["snapshot + observation_tables"]
  WORLD --> SNAPSHOT
  SVC --> SNAPSHOT
```

ASCII 兜底：

```text
DailyLifePlugin(DailyWatcherMixin, 9 个工具 mixin, MaiBotPlugin)
 ├─ DailyWatcherMixin._watch_loop (30s)
 │   ├─ advance_world_if_due (300s) → WorldStore.advance_world
 │   ├─ svc.advance_needs → apply_time_drift (≥10min) + _apply_room_environment
 │   ├─ due_hints / due_obligations / world_due / share / idle / summary / memory
 │   ├─ _proactive_due → maisaka.proactive.trigger；**返回 delivered，失败不消费状态**
 │   └─ 投递成功才推进 last_* / 去重 / 配额
 ├─ DailyService → LifeEngine/LifeState + MemoryLedger + status()
 ├─ WorldStore → 16 mixins + world_condition/chores/environment/facilities/due
 ├─ tools_* → DailyService / WorldStore
 ├─ AdminServer → build_dashboard → observer snapshot + admin APIs
 └─ ConfigCenter / ProviderRegistry / self_service
```

## 2. 状态所有权与持久化

| 所有者 | 状态 | 文件 | 规则 |
|---|---|---|---|
| LifeEngine | `LifeState`：需求/睡眠/认知/激素/伤病/计划/自由 schedule/obligations/courses/course_progress/… | `life_state.json` | 生活修改经 `DailyService`；`asdict` 保存，旧 state 缺新字段默认空 |
| WorldStore | 场景/物件/食物/制作/天气/医疗/感知/cleanliness/dirty_ware/chores/environment/income/ledger/… | `world_state.json` | 16 mixin 共享 data；所有写者必须 save；未知 json 损坏隔离 |
| MemoryLedger | 日/月/年/长期/公开/要事卡 | `memory.json` | 记忆正文不被 cognition 删改；`life_memory_edit` 可改/删/新建 major |
| ConfigCenter | admin overrides + audit | `admin_overrides.json` / `admin_audit.json` | secret 遮罩；旧 raw audit 加载清洗 |
| Observer/Admin | 只读快照 | `/api/observer/snapshot`, `/observer` | 只读；管理端看数字，模型端只体感/仪器 |
| `ui/open/` | 静态 UI 参考 | `ui/open/*.html` | 不接 live、不部署，旧演示数据 |

**核心不变量**：`LifeState` 与 `WorldStore` 是两条状态轴；不为新功能再造平行状态。课程不是
`WorldStore` 的数据；它是角色 `LifeState` 的学业/日程数据。配置中无全局课程。

## 3. 模块地图

- **入口/壳**：`plugin.py`（wiring、proactive 投递）、`service.py`、`watcher.py`、`admin_server.py`。
- **生活核心**：`core.py`（LifeState/LifeEngine）、`needs.py`、`nutrition.py`、`vitals.py`、`cognition.py`、
  `hormones.py`、`fitness.py`、`feelings.py`、`injury.py`、`guardian.py`、`memory_log.py`、`summary.py`。
- **世界**：`world.py` 组装 `WorldCraftMixin, WorldTravelMixin, WorldCookingMixin, WorldFoodTimingMixin,
  WorldSensesMixin, WorldAvatarMixin, WorldCatalogMixin, WorldEconomyMixin, WorldLocationMixin,
  WorldObjectMixin, WorldRulesMixin, WorldWeatherMixin, WorldHealthMixin, WorldPeopleMixin,
  WorldFoodMixin, WorldMedicalMixin`。共享 helper：`world_equipment/world_utils/world_const/
  world_condition/world_chores/world_due/world_entry/world_lookup/world_map/world_pricing`。
- **v0.24 环境**：`world_environment.py`（temp/humidity/CO₂/O₂/PM2.5/ACH、outdoor_reference、
  advance_environments、environment_summary、体感文本、apply_environment_effects）与
  `world_facilities.py`（window/ac/heating/purifier/sensor_read、central_ac、window_ach、heats）。
- **v0.25 课程**：`courses.py`（schema/normalize/upsert/due/next/study_queue/course_metrics/full remove）、
  `lessons.py`（readiness/attention/attend/skip/review）、`exams.py`（blueprint/record_exam）、
  `income_sources.py`（课程条件+term 绑定）、`world_catalog/economy`（物价/ledger）。
- **v0.27 时区/学期**：`timeutil.py`（local_dt/owner_tz/resolve_tz）、`semester.py`
  （semester_overview：phase/current_week/weeks/credits/upcoming，只读）；`life_course action=semester`；
  `observation_tables.semester` 摘要；`seed/acid_semester_v0.27.json` + `scripts/apply_v027_semester.py`。
- **v0.29 生理历史/曲线**：`metric_history.py`（10min JSONL、14天prune、默认24h可配置chart）、vm_power、activity自动收尾；
  `DailyService` 钩子、observer `#metricsHistory` SVG、`core.eat` 餐后 threshold event。
- **v0.28 时区收口**：`timeutil` 默认时区由 plugin `_timezone()`/on_load 同步；剩余 host
  fromtimestamp 迁到 `local_dt`（hormones/schedule/world_facilities/world_food/world_health/
  world_location/world_pricing）；`world_food_timing.meal_peak` 有意固定 UTC+8。
- **v0.23 观察/经济**：`observation_tables.py`、`observer_ui.py`、`world_economy`、`world_pricing`、
  `persona_fit.py`、`guardian.py`、`injury.py`、`income_sources.py`。
- **v0.22 创作/受限通道**：`providers.py`、`self_extension.py`、`host_adapter.py`、`tools_provider.py`。
- **工具层**：`tools_life.py`（生活）、`tools_courses.py`（课程/课堂，CourseToolsMixin）、
  `tools_world.py`、`tools_food.py`、`tools_health.py`、`tools_medical.py`、`tools_memory.py`、
  `tools_people.py`、`tools_provider.py`、`tools_self_extension.py`。

## 4. 工具面（29 个 @Tool）

- 生活：`life_status, life_set_plan, life_schedule, life_activity, life_request, life_eat, life_sleep,
  life_record_summary, life_models, life_use_model, life_toilet, life_drink, life_medical, life_day_review,
  life_summary_draft, life_daynote_edit, life_daynote_add, life_memory_edit, life_memory_status,
  life_memory_search, life_provider, life_self_extension, life_income, life_injury`
- 课程：`life_course`（课程/日程/overview/exam blueprint/record）、`life_lesson`（attend/skip/missed/review）
- 世界：`life_world`（28+ 动作：场景/物件/设施/植物/装备/商店/订单/设置/guide）
- 食物：`life_food`（定义/买/储/开/吃/做/配方/营养）

工具只做参数校验→状态/世界调用→人话 response。`@Tool` 数由 AST 扫描（见质量门）。

## 5. 关键耦合链

```text
env drift (300s) → temp/humidity/CO₂/O₂/PM2.5 (3–6位精度)
  → facilities (window ach; ac cool/dehumidify; floor/radiator + season/valve; purifier)
  → world_avatar.ambient_temp() → health_apply → body temp/comfort
  → apply_environment_effects → energy↓ / stress↑ / mood↓ / prefrontal↑ / sleep.quality↓
  → feelings (闷/干/灰/冷) + environment_feel（模型看不到数值）
  → sensors (购买+place_item) → sensor_read 仅该仪器指标
needs.apply_time_drift → hormones/cognition/fitness/vitals → mood/stress
courses.attend_lesson:
  readiness = .5+.3 energy + .15 cognitive_efficiency − .25 stress (satiety<.3 −.08)
  attention: focus1.0/daydream.25/phone.12/sleep.05
  Δm=.30*(min/60)*attention*readiness*(1−m)；prereq 用课前快照 .35
  focus 耗 energy/小压力；phone mood+/多巴胺适应；daydream 概率灵感；sleep 回能
  review: 单节点、prereq、每日120min/8次、同日 .4**n、耗少量 energy
  completion=.55*weighted_mastery+.25*covered+.20*review
  income scholarship: course_id + min_completion/min_mastery/min_attendance，period 绑 course term
```

## 6. 时钟 / 投递规则

- watcher 30s 一轮；world tick ≥300s；needs ≥10min；obligation 提前10min窗口。
- `_proactive_due` 返回是否至少一目标成功；空 targets/全部失败返回 False。watcher 只有 True 才推进
  `_last_obligation_due_keys`、`_last_world_due_keys`、last_share/idle/summary/memory 等状态（旧 bug 已修）。
- 重叠 obligations 用 seen key set，不再只看第一条。
- weather await 后重新读 WorldStore 合并 weather，防止旧 store 覆盖并发写入。
- 到期提醒不自动选择行为；obligation 到点由 she 自己决定 attend/skip。

## 7. 测试与质量门

- 62 测试文件/364 tests；v0.24 environment/coupling/facilities tests；v0.25 schema/lessons/mastery exam；
  v0.26 audit_fixes（课程完整性、环境精度、watcher、weather、guide action、major event、exam answers）；
  v0.27 timezone（UTC+8 vs UTC）与 semester_overview/seed/tool 集成；v0.28 timezone_closure（default_tz）；
  v0.29 metric_history（10min JSONL、observer SVG 可配置24h/3档6类、eat 阈值提示；介绍页愿景）。
- `test_quality.py`：plugin≤360、world≤200、tools_world≤730、broad except≤16、无 TODO、长行0、
  函数≤120、四个 section/config parity。
- `test_docs_consistency.py`：精确版本标题、README 现行文档、docs 索引、本地链接解析、STATUS 无
  “未开工”、实际 TestLoader 数与 STATUS 中数字相等、WORLD_GUIDE 与 runtime 同文。
- 更新文档时先看 `docs/README.md` 的 lifecycle 分类，历史数字不要当现状。
