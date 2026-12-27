# Changelog

## [0.1.3] - 2026-12-25 — 外卖待取可见 + 观测站运行状态

- **外卖待取**：`life_food list` 现在带 `pending_purchase`（待取/在途，剩余分钟、`claim_payload`）和内容提示；不再像不存在一样。领取用同样的 `def_id/qty/via` 调 `action=buy`。
- **到点提醒不被安静时段吞**：`food_purchase/cook/improvise/order/...` 等世界到点事件、约定 follow-up 在安静时段仍会送达（睡着仍不叫）；社交/分享/idle 的 quiet 规则保留。
- **观测站运行状态**：`snapshot.runtime` + observer 顶部状态条显示 QQ/NapCat 心跳（online/good/age；超时/离线提示）、近30分钟 API 余额/402 错误、warning/error 计数。
- 修复背景：12-24 23:06 外卖到点提醒被 quiet 门拦，待取鸡蛋没出现在 list，01:19前番茄吃光、satiety 近0。上线后01:50她收到提醒并领到2份鸡蛋，satiety 回到0.2。
- 556 tests OK（+3 runtime_health，+1 takeout）。
- **分享提醒自适应**：按今日+近24h成功分享（说说/群）调频；没发/发得少更频繁（0条→45分、门槛−0.15、nudge扣0.05），发得多更少（2条→180分/门槛+.08，3+→270分/门槛+.15）。
- **生蛋味觉**：生鸡蛋/生肉 taste 改为生腥反馈，不再沿用熟食的“蛋香嫩滑”；raw 吃 mood 加成0。**工具可用性**：life_food 缺食材/超量给中文 hint（先 list/买/改小 amount）。559 tests OK。
- **21–23点入睡窗**：褪黑素target 21–23提至.50（原23才升），circadian夜窗21起，bedtime_due 21–23每小时≤1次软提醒；不强制、硬打盹线不改。562 tests OK。
- **卫生间久留提醒**：awake且连续待在 bathroom≥45min→每小时最多1次轻提醒；用 world_enter 事件串回推、重复 enter 同场景不重置；睡着不发、不强制。564 tests OK。
- **卫生间禁止自动打盹**：bathroom 时 `sleep_progress(allow_auto_doze=False)`；低能量(≤.26)先提醒回home再睡，30min冷却；修复18:34 doze→18:44滑睡到02:44绕过45min提醒。566 tests OK。
- **卫生间不能主动睡**：`life_sleep(start/doze)` bathroom拒绝；**饥饿优先现成熟食**、list显式标变质；去 amount:1 误导示例。568 tests OK。
- **说说提醒门修复**：自适应threshold传入build_share_nudge，不再卡旧q_min .45；没发档.18/45分/扣.02。569 tests OK。
- **熟食外卖 def_id 容错**：buy 接受库存id/菜名；未知给defs hint。571 tests OK。
- **睡眠未读重提醒**：`sleep_review_resolved_at`标记；_maybe_sleep_catchup按wake每小时重提（6h），life_sleep_unread调用后停止。573 tests OK。
- **睡眠未读 capability**：manifest补 message.get_by_time_in_chat；查询失败显式返回不标已读。574 tests OK。

## [0.1.2] - 2026-12-23 — 从 0.1.1 到 0.1.2

公开 0.1.2 = 内部 900.84.5 的脱敏快照（上一公开版 0.1.1 = 900.36.1）。v0.1.1 tag/release 不改写。

### 新增与改进

- **QQ 空间社交**：内置发说说，可读自己的说说/好友新动态与评论点赞；可点赞、评论、回复；可选 `life_phone` 菜单。按自己的意愿，不自动刷。
- **睡眠与环境**：困意由清醒时长、睡眠债、精力与褪黑素共同影响；打盹兜底、睡过头不适；睡着时不看群聊/不回复，醒后可抽样、按序号挑读或粗览睡眠未读；尿意/寒冷/连续@可叫醒；22–24点催睡、CO₂ 发闷提示、环境长期适应与个体敏感。
- **食物与零食**：有限库存（20+ 种食品与库存点），吃完就没了；食堂/商店/外卖有路程与出餐时间；食材有生熟提示；`life_food` 参数别名与提示修复。
- **卫生与厨房**：厕纸/抽纸/洗手液/洗面奶有消耗；上厕所要先到卫生间并会用厕纸；可洗手、擦嘴、洗脸；吃完记嘴脏。做饭缺厨具会指路/可点外卖；**即兴做菜没写步骤也默认需要 prep+stove，洗碗要回厨房，bathroom 不能开火/洗碗**。
- **人体冷热与风场**：基础代谢产热、衣物 clo、温湿度/风速/辐射与窗开合/朝向/穿堂风共同算核心体温；冷热分级体感与提醒，联动心率、精力、心情/压力。
- **VM 创作工作台 0.7 / 扩展**：Blender 5.3.1、Godot 4.8，字幕/叠字、压缩、音频降噪/变速、批量处理、`vm_mcp`；PersonaProfile Pack、Provider 扩展、hook 接缝；数据护栏/轮转备份、记忆检索评测基线等可靠性修复。外部软件不随包。
- **其他**：收支来源/分类与电费开关、分享/约定/主动分享、睡醒想法、活动中途逐步结算、环境仪器与观察层补全等。

### 可靠性 / 小修

- `pending_next_thought` 送达后即消费，避免卡住后 idle 轻推永远被跳过。
- `wait(seconds=0)` 的宿主空转只在部分宿主版本存在；插件侧有提醒，不能拦宿主，详见已知问题。
- 说说轻推冷却 90 分钟、`share_qzone_min_urge` 0.45、发说说成功心情 +0.03。
- 测试：**552 tests OK**；另有快速全量耦合模拟。

### 发布说明

- 测试夹具、内部审计/部署资料、私钥/地址/账号与私人生活费逻辑均不随包。
- 完整发布检查见 `docs/RELEASE_AUDIT_v0.1.2.md`。

## [0.1.1] - 2026-12-21 — 睡眠系统更新（含午休 20–40 分钟）

- 夜睡 90min 周期（浅→深→浅→REM）；午休 40min（浅10/深15/浅10/REM5，建议 20–40、默认 30）；无事件打断就按周期走。
- REM（仅夜睡，每次 20%）偶发做梦；梦只写 `LifeState.last_dream`，不自动进记忆；模型可 `life_daynote_add(source="dream")` 或群里分享，也可不记。
- 困了会打盹（energy≤0.26 且无活动；≤0.12 困极强制），10 分钟没人管→睡着；醒来有惊醒/缓醒。
- 睡眠值、周期、打盹、醒来方式接入 watcher/tool/status/observer；`sleep_regularity` 只算夜睡。
- 午休周期 60→40 分钟；自动午休默认 45→30；`life_sleep(start)` 不填 minutes 时白天默认30、夜里480。
- 新增 7 个测试 → 396 tests OK；新增 `docs/SLEEP_SYSTEM_v0.36.md`。

### v0.1.0 发布前文档修订

- README：AI 生成声明补“但是作者也在使用这个插件，边用边改”；加“不妨点个star~”；token 3,100,093,143。
- README 定位段精简，并补“风险（已排查）”：已查/仍未担保如实标注；修 388→389 tests 字样。
- 定位澄清：给麦麦一条自己的生活线本身就是目的之一；外部扩展（VM 当电脑/控制电脑/玩游戏/做图/搞东西…）也是插件，让生活线更贴合这只机器人。
- 文档定位升级：新增 `docs/EXTENSION_BASE.md`（人格驱动的生活线中台/拓展底座：不同麦麦不同环境数值周边、只做中间计算、插件上还能挂插件；并标明当前已实现 vs 未来 Profile/hook 方向）。
- 新原创插件图标：暖纸底+深绿生活线手账+嫩芽+太阳+珊瑚书签；`assets/icon.svg` / `assets/icon.png`；manifest `display.icon` 改 local SVG（fallback `book-open`）。
- 新增 `docs/AI_GUIDE.md`、`docs/EXTENSION_REFERENCE.md`、根 `AGENTS.md`：给 AI 的读码/改动/审查指南与真实接口、扩展点。
- 褪黑素曲线修正：`HORMONE_TAU.melatonin` 0.7→2.5h，每小时步进不再瞬间从 0.05 跳到 0.68；并把 melatonin 记入模拟日记录。
## [0.1.0] - 2026-12-20

首个公开快照（内部 `900.35.1` 的脱敏版本）。

- 生活线：生活/世界/环境/课程/经济/营养/观察/记忆。
- 公开包不含内部部署文档、测试夹具、私有地址与密钥。
- 可选 Stellaris 桥工具副包（默认只读，可显式开写）。
- README 第一行 AI 生成声明；公开首版是先试验、后验证。

后续公开版本会单独排公开发布号；内部版本号继续按 `d0.xx` 走。
