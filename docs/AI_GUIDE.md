# 给 AI 的上手指南（v0.1.0）

你是被请来帮用户安装、审阅、修改或扩展「麦麦琐事（Maimai Daily）」的 AI。先读本页，再读代码。

## 先读这些东西

1. `README.md` —— 项目目的（实验/推测）、用法、免费开源声明、数据安全风险。
   - 先看一眼 `docs/EXTENSION_BASE.md`：目标是**给麦麦一条自己的生活线** + **人格驱动的拓展底座**——不同麦麦→不同环境/数值/周边；核心只做中间计算；上层可再挂插件；外部扩展（VM 当电脑/控制电脑/游戏/做图…）也是插件。注意文档里“已实现 vs 未提案”的界线。
2. `docs/DATA_SAFETY.md` + `docs/AI_DEPLOYMENT_GUIDE.md` —— 任何部署/更新/恢复/迁移/卸载前**先**按它做。
3. 本页 → `docs/EXTENSION_REFERENCE.md` → `docs/ARCHITECTURE.md` → 要改的具体模块。
4. `LICENSE`、`docs/LICENSE_NOTES.md`、`AUTHORS.md` —— 许可 MIT；MaiBot 宿主 GPL-3.0 / SDK LGPL-3.0，不是同一种协议。
5. 版本规则：`docs/VERSIONING.md` —— 正式 `0.1.0`；内部大版本 `900.x`；前沿 `800.x`。

## 事实卡

- 当前公开正式版：**0.1.0**；内部开发标签：**900.35.1**（`_manifest.version` 必须写纯三段，MaiBot 会校验；内部 900 也是三段）。
- 插件 id：`github.jinzuan.maimai-daily`；作者表：`AUTHORS.md`；许可证 MIT。
- 28 个 `@Tool`（`maimai_daily/tools_*.py`）。`LifeState` 是生活数值的唯一状态；`WorldStore` 是世界。
- 最近内部测试：**389 tests OK**；另外做过多轮手测和两次脱敏审查。
- **这只是实验**：一种推测是“麦麦缺少自己的生活线”；不是被证明的结论，不要把宣传写成事实。

## 红线（不要做）

- 绝不把 `data_dir` 指到 MaiBot 原始数据库、别的插件目录、系统/家目录或 CWD：用插件目录下独立 data（留空）或新的空绝对目录。
  `maimai_daily/data_safety.py` 会拒绝 root/home/CWD/plugin dir、含 `.db/.sqlite`、无归属非空目录；通过后写 `.maimai-daily-data`。
- 不写 `config.toml`、`token.txt`、运行态文件、备份文件到 Git/公开 Issue。不要把真实 IP、token、账号、内部文档拷进公开仓库。
- 不改已发布 Release/Tag 的承诺；要改发新版本/新号（见版本规则）。不要替用户提交插件中心 Issue，除非用户明确授权。
- 不把 MIT 说成和 MaiBot 的 GPL-3.0 相同；不改 LICENSE，除非用户明确要求。
- 不伪造测试/验收：只写实际跑过的命令和结果。代码没验证就写“未验证”。

## 仓库地图

| 位置 | 作用 |
|---|---|
| `plugin.py` | MaiBot 适配壳；`DailyLifePlugin` 混入各 tools mixin；配置模型/生命周期；≤360 行硬门 |
| `maimai_daily/core.py` | `LifeState`/`LifeEngine`（保存、计划、活动、睡眠、吃、喝、排泄、事件） |
| `maimai_daily/service.py` | `DailyService`（按日 open/save/status、活动、睡眠、advance_needs） |
| `maimai_daily/needs.py` | `apply_time_drift`：精力/饱腹/水分/压力/健康/营养储备/激素/认知的耦合入口 |
| `maimai_daily/nutrition.py` | 单一 `NUTRIENT_SPECS` 注册表（31 字段/20 储备）；加营养项只加一条 spec |
| `maimai_daily/world*.py` | `WorldStore` 多 mixin：场景/物件/环境/设施/烹饪/制作/经济/医疗/天气/感官 |
| `maimai_daily/tools_*.py` | 28 个 `@Tool`：`life_*` 工具面 |
| `maimai_daily/providers.py` | `ExperienceProvider`/`CommentProvider`/`CreationProvider` 协议 + `ProviderRegistry` |
| `maimai_daily/admin_server.py` | 本地只读后台 + observer/admin API；含观察层来源门禁 |
| `maimai_daily/observer_ui.py` | 观察页 HTML/JS（大字符串） |
| `maimai_daily/data_safety.py` | 数据目录守卫 + 免费开源声明常量 |
| `docs/` | 所有说明；`docs/WORLD_GUIDE.md` 必须与 runtime `WORLD_GUIDE` 一致 |
| `assets/icon.svg` / `icon.png` | 插件图标「生活线手账」；manifest `display.icon` 的 local 路径 |
| `tests/` | 389 tests；quality gate + docs consistency + 行为测试 |
| `extras/stellaris_bridge/` | 可选 Stellaris 工具副包（默认只读；gateway + plugin） |

## 改代码的固定动作

1. 读 `tests/test_quality.py`。硬门：`plugin.py` ≤360 行、无 >120 行、函数 ≤120、`world.py` 类体积、broad except 上限等。
2. 加**配置字段**要**三处同步**：`AdminSection`（plugin.py，Pydantic） + `AdminConfig`（maimai_daily/config.py，dataclass） + `config.example.toml`；否则 quality tests 失败。其余 section 同样三边一致。
3. 加**工具**：在对应 `tools_*` mixin 写 `@Tool(name, brief_description, detailed_description, parameters, timeout_ms)` + async 方法，返回结构化 dict；确认它已混入 `DailyLifePlugin` 的基类列表。
4. 改 `WORLD_GUIDE`（模型看到的指南）必须同时改 `docs/WORLD_GUIDE.md`（docs consistency 会比对）。
5. 改**营养**只改 `nutrition.NUTRIENT_SPECS`；改**状态字段**要顺手 `LifeEngine.load` 默认值和读取，保持旧存档兼容；数值是软模拟，别写医疗断言。
6. 改**版本/测试数/文档**：`_manifest.version` 与 `docs/STATUS.md` 第一行、README、CHANGELOG、`docs/ARCHITECTURE.md`、`docs/README.md` 链接和 docs consistency 保持一致。
7. 运行：`python -m unittest discover -s tests -q`（当前应 389）。文档改动也跑 `tests.test_docs_consistency`。
8. 发布前：`docs/DATA_SAFETY.md` 的「最小备份清单」、两轮脱敏扫描、`compileall`、链接检查、`git diff` 人工读。

## 常见坑

- `plugin.py` 很容易超 360 行：把 helper 放 `maimai_daily/` 新模块，不要滥用压缩行/删空行到不可读。
- 不要改 `WORLD_GUIDE` 一处不改镜像；不要只改 `config.example` 不加 schema。
- `_data_dir` 相对路径现在**相对插件目录**（不是 CWD）；空字符串=插件目录/data。不要绕过 `data_safety` 守卫。
- observer 页/API 有**来源门禁**：`admin.observer_block_ips` + `observer_host_key`（宿主 unlock cookie）。改路径/代理须保持 gate；nginx 只透传 X-Real-IP，别恢复按公网 IP 一刀切。
- 公开仓库的 `AUTHORS.md` 有真实署名（作者表）；其它文档避免新增个人账号/IP/域名。
- 环境可能没有 `tzdata`（Windows 本地模拟）；runner 时区已有；脚本才用固定 UTC+8。

## 外部/私有的，不要虚构

- VM / Minecraft / Stellaris / DSH 的**非开源接口**见 `docs/EXTERNAL_INTERFACES.md`。主包不含 VM/MC/群星代码；只包含 `minecraft_session.json` 读取器。
- Stellaris 可选副包见 extras README；它依赖 Yidhar stellaris-mcp（MIT），需要 Windows + 游戏 + stl；默认只读。

## 如果你只做审查

- 以 `docs/EXTENSION_REFERENCE.md` 为接口清单；先跑测试，再看 `git diff`；用 `docs/DATA_SAFETY.md` 的 threat model。
- 不要把“没有验证”的内容写成已经验证；欢迎给 GitHub Issue 反馈。
