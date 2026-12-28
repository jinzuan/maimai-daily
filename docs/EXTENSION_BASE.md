# 拓展底座 · 人格驱动的生活线（设计说明）

> 这是**目标与架构愿景**，不是“已经全部做到”的功能清单。现状与差距在第 2 节标清楚。
> 当前公开版请参见根目录插件清单和 [版本记录](../CHANGELOG.md)。

## 一句话

「麦麦琐事」首先想**给麦麦一条自己的生活线**；同时它是**人设驱动的生活线中台**：同一套时间、需求、营养、睡眠、认知、情绪与世界的约束计算，接上不同麦麦的人设、环境、数值与周边配置，就长出不同的她的生活——上面还可以再挂插件。

- **生活线本身就是目的之一**：不是给某一位麦麦写死固定剧本；是让每只麦麦有连续的日常、今天与自己的周围。
- **人格是输入**，不是把某位麦麦的名字和设定写死在核心里。
- **插件只做中间层计算**：连续时间、需求/数值、因果约束、世界规则、持久化和可读快照。
- **外部扩展也是插件**：给 MaiBot 接一台 VM 当电脑、让它自己控制一台电脑、玩游戏、做图、搞点东西……都是挂在这条生活线上的能力；装不装都可以，目的是让这条生活线更贴合那只机器人。
- **底座可单独运行**；上层插件可以不存在，也可以随时摘下。

## 三层结构

```
MaiBot 宿主：人设 / 记忆 / 群关系 / 模型 / 消息平台
        │  Persona / Profile 适配
        ▼
Profile Pack（按麦麦不同而不同 · 数据）
  环境：住所/城市/天气/房间/周边设施
  数值：体质基线、作息倾向、营养/精力/睡眠的参数
  周边：日程、课程、熟识的人、收入/家庭……
        │
        ▼
生活线中台（本插件 · 只做中间计算）
  LifeState + LifeEngine + DailyService
  needs / nutrition / hormones / cognitive / sleep
  WorldStore（场景/物件/环境/设施/经济/医疗/…）
  边界校验 · 事件 · 存档 · 迁移 · 只读快照
        │  稳定读接口 / tools / observer API / Provider 协议
        ▼
上层插件与体验（可插拔）
  外部能力插件：VM 当电脑 / 控制电脑 / 玩游戏 / 做图 / 创作 / Provider / 外部桥
  第三方 Provider / 领域插件 / 外部桥 / 玩法与呈现
```

### 底座原则

1. **人格驱动，不是写死**：不同麦麦落到不同的 Profile；核心代码不该出现“这位麦麦必须住在哪/爱吃什么”的常量。
2. **只做中间计算**：核心提供生活状态的因果、约束和持久化；台词、剧情文体、外部媒体等交给宿主与上层。
3. **单向依赖**：上层插件 → 底座；底座**不 import** 任何上层插件，也不要求它在场。
4. **软模拟有边界**：数值是推测性的相对量，有 hard bounds，不是医学诊断/真实测量；人格设定也不能越过安全边界。
5. **状态只有一个真相**：状态在 `LifeState` / `WorldStore`；扩展不要另建一份平行状态或直接改 JSON。
6. **数据自带归属**：每个实例的 `data_dir` 独立；Profile、扩展和存档随麦麦实例走，不互相串。

## 2. 现在已有什么（v0.1.0，已验证）

- **宿主身份**：`identity.mode=inherit` 读 MaiBot 昵称/别名、当前人设的昵称，最后回退 `display_name`；`host_adapter.resolve_display_name`。**目前只取了名字，不是完整人设解析**。
- **按实例隔离**：`data_dir` 独立；`life_state.json` / `world_state.json` 各自保存。不同实例=不同的生活数据。
- **可配置的差异**：`[world]`（天气地点/经纬度/开关）、`[targets]`、`[access]`、`[admin]`、`[providers]` 等都在部署配置里，可每个实例不同。
- **可数据驱动的世界**：`WorldStore` 的场景、物件、植物、环境设施、课程/日程、经济、医疗等状态都能由数据长出来；`world_guide` 给模型的世界说明可独立维护。
- **扩展入口**：28 个 `@Tool`；`EXTENSION_REFERENCE.md` 的 `ExperienceProvider`/`CommentProvider`/`CreationProvider` 协议；`ProviderRegistry`；`AdminServer` 的只读 snapshot/metrics-history；`WorldStore` 多 mixin；外部 Stellaris 可选副包。
- **可观测**：`/api/observer/snapshot`、`/api/observer/metrics-history` 及 `/observer` 页面，方便上层读取与呈现。

## 3. 还没做到的（诚实标注，欢迎一起做）

当前 **没有**一套完整的“人设 → 全部环境/数值/周边”自动编译器，也没有通用第三方插件总线：

- 没有通用 `PersonaProfile` dataclass / JSON schema / 校验器；
- 没有把完整人设文本自动映射成环境、初始数值、周边名单的 compiler；
- 没有多套 Profile 的加载/选择/迁移/冲突处理；
- 没有正式的输出 hook bus / 扩展包注册表 / 细粒度权限；
- 跨插件调用目前主要靠 MaiBot 自己的插件依赖、我们公开的只读 snapshot/API 与 provider Protocol；**直接 import 内部模块不是稳定合约**。

上面这些是方向，不是已交付。要动手前先在 Issue 里对齐 schema 与兼容策略。

## 4. 未来 Profile Pack（提案，尚未实现）

把“不同麦麦”装进一个可校验、可分享、可版本化的数据包；核心不猜也不硬编码：

```json
{
  "profile_version": 1,
  "name": "某个麦麦",
  "world": {"place": "某城市", "home": "某住处", "scene_seed": "…"},
  "baseline": {"sleep_need_hours": 8.0, "appetite": 0.5},
  "context": {"courses": [], "familiar_people": [], "schedule": []}
}
```

- **数据不是代码**：Profile 只填参数与素材引用，不执行脚本；必须过 schema、范围校验和默认回退。
- **参数分优先级**：默认值 < Profile < 用户/部署显式配置；冲突要能解释、能回滚。
- **可移植**：换一位麦麦=换一份 Profile；核心算法不改。没有 Profile 时用安全默认也能跑。
- **可撤销**：任何 Profile 改变都要有记录/备份，别把旧存档悄悄改坏。

## 5. “插件上面再插插件”（提议的形态）

这里的“外部扩展”**本身就是插件**，不是另一套东西：VM 当电脑、远程控制一台电脑、玩游戏、做图、搞东西……只要做成 MaiBot 插件并挂到生活线的读接口/写入约定上，就是上层插件的一类。它们和本底座一起，服务于“给这只麦麦一条更贴合她的生活线”。

建议上层拓展按以下方式挂在底座上（不要求 fork、不复印核心）：

- **第三方 MaiBot 插件**：用 MaiBot 的插件依赖声明依赖本插件（`dependencies` 的 `plugin` + `version_spec`），工具名用自己的前缀；独立 data；可卸载后底座仍运行。只使用公开的 tool / snapshot / provider 接口。
- **Provider 插件**：实现 `ExperienceProvider`（+可选 `CommentProvider`/`CreationProvider`）并注册；核心只做调度、状态与安全。
- **领域扩展**：新的世界域/数值耦合优先以 `WorldStore` mixin 或新 `Provider` 形态加入，不把个别人设需求塞进 core。
- **外部桥/外部工具**：VM、Minecraft、Stellaris、DSH 等通过工具/会话文件/HTTP 网关接入；不要求别人拥有作者自用的私有桥（见 README 的内部桥说明）。
- **Hook**：未来希望提供只读事件/推荐订阅（例如“每天结算后”“观察层新增字段”）——目前没有正式 hook bus，需要先定接口。
- **版本策略**：公开底座 `0.1.x → 0.2.0` 时，第三方依赖用 `version_spec` 锁定；破坏性改动必须出新 minor 且写迁移说明。

### 避免的写法

- ❌ 把某一位麦麦的名字、年龄、食物、房间、朋友糊在核心常量里；
- ❌ 上层直接写 `life_state.json` / `world_state.json` 绕过校验与事件；
- ❌ 底座 import 上层插件，或要求所有用户安装同一个“私货”；
- ❌ 为加一个玩法复制整个底座；改动只在插件里做增量。

## 6. 未来实现清单（给下一个 AI/贡献者）

- [ ] 定义 `PersonaProfile` + `profile_version` + schema，提供样例和默认值；
- [ ] loader：默认 < profile < 部署覆盖，冲突解释、备份/回滚、旧档兼容；
- [ ] 选 Profile 的 admin/observer UI 与只读展示；
- [ ] 提供早年的、稳定的扩展接口文档（读 snapshot / provider），再讨论 hook bus；
- [ ] 写“两种 Profile 跑同一核心”的验收测试：环境/数值不同、核心行为一致可解释；
- [ ] 验收“卸载上层插件后底可独立运行”、上层插件数据隔离；
- [ ] 给扩展打包最小清单：id、依赖版本、权限、工具前缀、数据目录约定。

## 7. 相关文档

- `docs/EXTENSION_REFERENCE.md` —— 当前真实接口、可调用点与验收清单。
- `docs/AI_GUIDE.md` —— 给 AI 的读码/改动路线与红线。
- `docs/ARCHITECTURE.md` —— 当前模块/数据流。
- `docs/EXTERNAL_INTERFACES.md` —— 非开源外部接口（仅说明，不随包）。
