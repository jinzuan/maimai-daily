# Changelog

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
