# Changelog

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
