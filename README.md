本插件由生成式 AI（DSH / DeepSeek Harness）生成，人工仅负责测试部分，但是作者也在使用这个插件，边用边改；估计有大量内容无法真实测试到，欢迎反馈。

> 本插件（麦麦琐事）为免费开源的插件，至少此版本为免费开源提供的版本，由作者表（AUTHORS.md）所列作者开发维护。本插件作者的确在使用。免费插件，请勿转卖。开源地址：https://github.com/jinzuan/maimai-daily

> ⚠️ **数据安全风险**：本插件是实验版，不能保证不会影响你的数据。**使用前请先备份 MaiBot、插件配置与 data_dir；如果对此有顾虑，请不要使用，等待正式版。** 只把 `data_dir` 设为独立的专用目录，绝不要指向 MaiBot 原数据库/其它插件目录。详见 `docs/DATA_SAFETY.md` 和 `docs/AI_DEPLOYMENT_GUIDE.md`。

# 麦麦琐事 · Maimai Daily

**截至目前版本，token 消耗：3,382,556,037 tok。**

如果您觉得这个项目对你有帮助，不妨点个star~

<p align="center"><img src="assets/icon.png" width="148" alt="麦麦琐事插件图标：暖纸底、深绿手账、金色生活线、嫩芽与太阳"></p>

**当前公开版：`0.1.1`**（首个公开快照 `0.1.0`） · MaiBot 插件 id：`github.jinzuan.maimai-daily` · 许可证：MIT

> 这是一个**实验性尝试**，不是成熟产品。请先读下面的“为什么做这个”和“已知限制”。

## 为什么做这个（我们的思路，只是一种推测）

麦麦现在更像一个“常驻聊天机器人”。我们**推测**：她可能还差一步——缺少一条属于自己的**生活线**：
连续的时间、自己的计划与活动、吃睡和身体状态、会变化的世界，以及别人能在旁边看见的轨迹。

所以这个插件想试着补上这部分：不是把她变成“更会聊天”，而是给聊天之外加一条可以持续、可以回头看、可以由她自己选择下一件事的生活线。
**这也只是一次实验**：我们不知道“有生活线就会更像活着”是不是对的，也没有证明它能让人更喜欢她；欢迎把它当作可改的探索底座，而不是一个宣称有效的答案。

## 定位：人格驱动的拓展底座

**给麦麦一条自己的生活线，本身就是目的之一。** 它该随每只麦麦的人设不同而不同：环境、数值、周边配置来自 Profile，而不是写死在核心。本插件只做中间计算（时间、需求、营养、睡眠、认知、情绪、世界约束与持久化）；VM 当电脑、控制电脑、玩游戏、做图、搞东西等**外部能力也是插件**，为了让生活线更贴合这只机器人。

`v0.1.0` 已有独立 data_dir、昵称/人设名继承、WorldStore 数据驱动、Provider 协议与只读快照；完整的 PersonaProfile 编译、通用 hook bus 仍是设计方向。见 [docs/EXTENSION_BASE.md](docs/EXTENSION_BASE.md)。

**风险（已排查）**：
- 已查：只写独立 `data_dir`（原子替换；不写 SQLite/宿主数据库）；`data_dir` 守卫拒绝根/系统目录/含数据库/陌生非空目录；两轮脱敏审查0命中；内部 396 tests 通过。
- 仍未担保：AI 生成、实验版，大量输入/平台/工具组合未实测；跨文件无事务（磁盘满、断电、代码 bug 可致数据损坏）；数值是虚构模拟，不能作医疗/财务依据；公开观察层/弱 token 有泄露风险；VM/MC/群星等外部桥不随包，也不受本包保证。
- **先备份；有顾虑就不要用，等正式版。** 详见 `docs/DATA_SAFETY.md`、`docs/AI_DEPLOYMENT_GUIDE.md`。

## 它是什么

给麦麦（显示名继承 MaiBot 人设，可回退 `display_name`）一套长效状态和工具：

- **生活**：计划、活动、承诺、睡眠、精力/心情/压力、饱腹/水分、健康、伤害/疼痛。
- **睡眠**：夜睡 90min 周期（浅/深/浅/REM）、午休 20–40 分钟（默认 30）、REM 偶发做梦；打盹→睡着、惊醒/缓醒；梦不自动进记忆。
- **身体**：激素、心率/呼吸等生理模拟、营养（31 个字段 / 20 项储备）、月经周期（默认关闭）。
- **世界**：可增长的场景、物件、植物、宠物、食物与腐败、烹饪/制作、家务、天气、医疗。
- **环境**：房间温湿度、CO₂/O₂、PM2.5、窗/空调/暖气/净化器（都是模拟量，不是传感器）。
- **课程/日程**：课表、到点提醒、学习/掌握度/考试、奖学金、班表。
- **经济**：钱包/银行/收入/订单/同一本 ledger。
- **观察**：只读 `/observer`、`/api/observer/snapshot`、管理仪表盘。
- **记忆**：日/月/年/长期分级，按字数预算压缩。
- **扩展**：provider 生态、自助扩展（默认关闭）。

> 数值系统是**生活软模拟**，不是医疗、心理或营养诊断；没有一件事是真实人体/真实世界的测量。

## 安装与配置

要求：MaiBot（主机 `1.4.x`；插件 SDK `2.0.x` 起）。兼容范围见根目录 `_manifest.json`。
本快照**没有在其它 MaiBot 版本/平台上做过完整验证**。

1. 从本仓库的 GitHub Release 下载源码（或直接 `git clone`），把**仓库根目录**放到 MaiBot 插件目录里。
   根目录必须有 `plugin.py`、`_manifest.json`；**不要**把 `config.toml` 上传/提交。
2. 复制配置样例：
   ```bash
   cp config.example.toml config.toml
   ```
3. 最小配置：设置 `[plugin] enabled = true`、`display_name`、`timezone`、`data_dir`。
   模型推荐 `[llm] mode = "inherit_host"`（用 MaiBot 的模型配置）；若要主动提醒，填 `[targets] stream_ids`。
4. 其它可选模块默认关闭（`[world] enabled=false`、`[admin] enabled=false`、`[self_service] enabled=false` 等）。
   首次运行建议先保持关闭，用 `life_status` 观察状态；等确认数据目录和模型可用再逐项开启。
5. 请勿提交 `config.toml`、`data/`、`token.txt`、密钥或真实聊天流 ID——`.gitignore` 已提供基础规则。

配置字段都在 `config.example.toml` 的注释里。配置样例 `config.example.toml` 的注释为**中英双语**（Bilingual comments）。`data_dir` 为空时使用插件目录下 `data`。

## 怎么用（给 MaiBot / 麦麦的工具）

安装后，模型会看到 28 个工具（`@Tool`）。常用：

| 工具 | 用途 |
|---|---|
| `life_status` | 看当前状态、精力/心情、认知、营养感觉（这是最常用的入口） |
| `life_set_plan` / `life_schedule` | 计划和日程 |
| `life_activity` | 开始/结束当前活动（学习、工作、放松、出门等） |
| `life_food` | 吃/喝/看今日营养；食物 `nutrition` 由模型估算填，拿不准留空 |
| `life_sleep` / `life_toilet` / `life_drink` | 睡眠、排便排尿、喝水 |
| `life_world` | 世界：场景、物件、天气、环境、设施、医疗等 |
| `life_course` / `life_lesson` | 课程、课表、掌握度 |
| `life_medical` / `life_injury` | 就医流程、伤害与治疗 |
| `life_memory_*` / `life_day_review` / `life_daynote_add` | 记忆与日记 |

例子（直接对麦麦说也行）：`“查一下你现在的状态”`、`“计划一下今晚做什么”`、`“去学习一小时”`、`“看看今天吃的营养够不够”`。
工具返回是给模型的**上下文**，不是保证用户看到的就是真相——模型可能在工具失败时误述，请以状态/错误为准。

## 非开源外部接口（本包不包含）

有几个能力是**私有部署的接口**，这里只留下约定/文档，不随包附带、也不要求你装：

- **虚拟机/小电脑**：`vm_status`、`vm_power(action=start|stop)`、`vm_exec` 等，由外部桥接插件提供；本插件没有这些工具。见 `docs/EXTERNAL_INTERFACES.md`。
- **Minecraft**：`mc_session`、`mc_action` 等外部工具；本包只包含读取 `data_dir/minecraft_session.json` 信号的代码（存在就同步活动，不存在就无效果）。
- **群星 / Stellaris**：可选的自制**工具副包**在 `extras/stellaris_bridge/`；需要另行安装 Yidhar `stellaris-mcp`、`stl` 启动器、原版游戏和宿主机网关。主包不带游戏、不带 MCP、也不带任何账号/令牌。
- **DSH / DeepSeek Harness**：是首版的生成工具，**不是运行时依赖**；本插件也不调用 DSH 服务。运行时只使用 MaiBot 宿主 SDK。
- 这些接口怎样接、各有哪些字段，请看 `docs/EXTERNAL_INTERFACES.md`。

> 你也可以完全不用这些外部接口：核心生活线在没有 VM/MC/群星 的环境里也能跑。

## 可选桥接工具副包

`extras/stellaris_bridge/` 是一个可独立安装的 **Stellaris 桥接工具副包**（MIT；该副包有自己的 README 和 `_manifest.json`）：
包含 MaiBot 侧的 `suda_stellaris_bridge` 插件、只读+可选写网关和配置示例，**不包含**游戏、Yidhar 的 MCP 代码、账号或任何私有主机路径。
默认只读；需同时设置插件 `allow_write=true` 与网关 `--allow-write` 才会开放写工具。

## 测试与已知限制

- 这是**AI 生成**的代码：**估计大量输入、平台边界与工具组合没有被真实测试到**。公开前，内部跑了 396 条 unittest（全过）和两轮脱敏审查；但测试夹具绑定私有部署，未随这个公开快照发布，换环境不能保证全过。
- 所有数值（激素、心率、营养、健康、课程掌握、经济、世界……）都是**虚构模拟**；不能用于医疗、法律、财务等现实决策。
- 只在有限的 Windows / 中文环境做过手工验证。没有承诺跨平台、并发、多实例、升级迁移、性能。
- 外部接口（VM/MC/群星）不随包，缺了它们时一些提示词提到的工具会不存在（这是正常的）。部分 `docs/WORLD_GUIDE.md` 文本仍可能提到这些外部工具，只作为说明。
- 有 bug/建议请开 GitHub Issue：链接见仓库页面。

### 已知问题（2026-12-21 记录，待后续路线图处理）

下面是在继续开发/使用中确认的已知问题；**当前公开快照还没有修复这些**。这里只记录现状和后续方向，不是版本承诺。完整路线图暂不随公开快照发布。

- **环境数值容易长期停在舒适区，感官上几乎没变化**：温湿度/CO₂/PM2.5 虽然有数值和 tick，但关窗仍按固定 0.4 次/小时换气，固定 CO₂ 源下平衡约 620ppm，到不了会触发“闷”的 1000；天气数据未启用时湿度用固定缺省；体感阈值偏极端，所以日常没有“空气挺舒服/有点油烟味”这种反馈。**没有空气清新度、异味强度、环境历史曲线；人体散热、场景人数、设备发热也还没接进室温/CO₂ 模型**（`people_count` 目前只是按小时的 0/1 占位）。
- **做一件事的中途，数值不会一直变**：睡眠的精力恢复目前是醒来时一次计算（睡眠中仍会按漂移扣精力）；运动/工作/学习/创作等活动的主要收益在完成时一次加，中途放弃没有按比例的部分。后续要改成每个 tick 按时间逐步累计、结束只补差额，重载/中断不重复结算。
- **分享和主动找人的额度/事件驱动尚未实现**：后续设计是群分享每日 2–5 条预算（按实际发出计数），说说按“值得分享的事件”驱动、不套每日额度，主动找某个人聊天才用按对象每日额度且沉默不扣额。当前公开快照只有旧的 `share_urge`/冷却提示，群分享预算、说说发布、按对象主动额度以及事件候选、去重和决策记录都还没做。
- **群星停在事件窗口时不会自己动**：公开快照还没有“游戏停在待选事件窗口时自动唤醒、事件处理后用 `stellaris_run_until` 继续”的 watcher；这项能力目前只在内部开发版做过验证，未随公开快照发布。另：`stellaris_power(action='start')` 曾在游戏其实已启动后返回连接断开错误，暂无稳定复现。
- **Minecraft 进其他服务器尚未实现**：需要先有目标服务器的版本、模组和地址等信息，不能空手进服。
- **其他仍存在的老缺口**：环境长期适应/个体差异，设施电费/滤芯/水耗/噪音/自动定时，admin 并发锁，`sleep_debt`、`recall_clarity` 接检索，UI durability/dirty 面板，正式 ComputerProvider adapter、视频候选发现等。

## 开源、许可与致谢

- 本仓库代码与文档：**MIT**（见 `LICENSE`）。
- **MaiBot**（GPL-3.0，宿主机；未随包）、**MaiBot Plugin SDK**（LGPL-3.0）、**Yidhar stellaris-mcp**（MIT，可选副包的外部依赖）、Open-Meteo（天气 HTTP）。完整链接/许可见 `THIRD_PARTY_NOTICES.md`、`docs/OPEN_SOURCE_STACK.md`、`docs/LICENSE_NOTES.md`。
- 营养参考值来自 WHO、NIH ODS、中国 DRIs 2023 的公开资料（近似值，不是个体建议）。
- 内部的桥为作者自用。若您有类似需求，可以参考文档进行拓展；我们在用的部分拓展未经过作者允许，出于礼貌，包不会进入此仓库，请您谅解。

- **提醒**：免费插件，请勿转卖——这是作者的道德请求，MIT 许可本身并未（也无法）禁止再分发。
- **作者对第三方改进的态度**：作者不反对第三方更新迭代并使用代码生产更高质量的作品；但不希望被原样（或只改个名字、去掉几行标注，或只进行小修小改）就转卖，更不希望会变成病毒载体。请维护清朗的网络环境！（作者不会将插件在任何平台售卖，请勿上当受骗。）

## 版本与目录

- 公开正式版：`0.1.1`（无前缀）。内部开发版用大主版本 `900.x`（当前 `900.36.1`），前沿测试版用 `800.x`；规则见 `docs/VERSIONING.md`。
- 本仓库是内部 `900.36.1` 的脱敏快照，不是内部开发的完整历史。
- `docs/ARCHITECTURE.md`：结构和数据流。
- `docs/SLEEP_SYSTEM_v0.36.md`：睡眠周期 / REM 偶发做梦 / 打盹 / 惊醒缓醒。
- `docs/AI_GUIDE.md`：给 AI 的上手/改动/审查指南；`docs/ICON.md`：图标「生活线手账」设计说明；`docs/EXTENSION_REFERENCE.md`：接口与拓展参考。
- `docs/DATA_SAFETY.md`：数据安全审查与备份；`docs/AI_DEPLOYMENT_GUIDE.md`：给 AI 的安装/更新/恢复/卸载 SOP。
- `docs/PLUGIN_MARKETPLACE.md`：怎样提交到 MaiBot 插件中心（还**未提交**）。
- `docs/RELEASE_AUDIT_v0.1.0.md`：两轮脱敏审查记录。

## 观察层访问门

`AdminServer` 的观察层（`/observer`、`/api/observer/snapshot`、`/api/observer/metrics-history`）支持按来源 IP 的门禁：`admin.observer_block_ips` + `admin.observer_host_key`（宿主机用 `/observer?host_key=<key>` 解锁一次，写 HttpOnly cookie）；其它 IP 访客照旧；无 cookie 返回 302。反向代理需设可信 X-Real-IP。详见 docs/OBSERVER_ACCESS.md。
- `docs/RELEASE_AUDIT_v0.1.1.md`：v0.1.1 睡眠系统发布审计。
