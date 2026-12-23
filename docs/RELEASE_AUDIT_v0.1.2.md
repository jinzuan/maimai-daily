# v0.1.2 发布审计

日期：2026-12-23。来源：内部 900.84.5 的脱敏公开快照（上一公开版 0.1.1 = 900.36.1）。v0.1.1 tag/release 不改写。

## 本版范围

- 从 0.1.1 到 0.1.2 的大版本汇总：睡眠/环境动力、有限食物库存与卫生、厨房门禁、QQ空间社交/配图、热平衡与风场、VM 创作工作台桥接、PersonaProfile/Provider 扩展、可靠性修复等。逐项见 `CHANGELOG.md`。
- 同日最后修复：20:00 live 发现 bathroom 里 `life_food improvise` 只给 name/ingredients/minutes 时 `tool_types=[]`，`select_tools` 直接通过；20:11 `life_world wash` 也未校验场景。补：improvise 无任何工具声明默认 `prep+stove`；`manual_wash_action` 当前场景无 `prep` 时返回 `need_kitchen`。
- 用她的 live `world_state` 副本离线模拟：bathroom → `missing_tools` / `need_kitchen`；`enter home` 后同一“葱花炒蛋”能 started（11分钟），wash 成功。不碰 live 状态。
- 公开包不含 `living_allowance.py` 和 service 挂钩（私人生活费不进公开）；不含测试夹具、内部审计、部署资料、密钥/地址/账号。

## 检查

- 主仓 `python -m unittest discover -s tests -q` → **552 tests OK**（新增 `tests/test_v084_kitchen_guard.py` 2条）。
- 质量门：docs consistency + quality OK（含文档镜像/测试数/函数长度）。
- 公开树 `python -m compileall -q maimai_daily plugin.py` OK；本地 import AST 无缺失模块/无 living_allowance 残留。
- manifest：version `0.1.2`、host 1.4.0–1.5.99、capabilities 新增 `api.call`。
- 真实上线验证（内部 900.84.5）：20:41:00 loaded=27；20:00 bathroom 事件复现后修复、离线副本验证。
- 全树公开内容请再跑脱敏扫描（不把私钥、服务地址、账号、个人生活费写进包）。

## 未验证 / 已知限制

- 这是实验版：大量输入/平台/工具组合未实测；睡眠/体温/营养/经济等为虚构软模拟，不是医疗/财务建议。
- 部分宿主 `wait(seconds=0)` 仍可能空转；插件只能提示，不能改宿主代码。
- 生熟仅提示、无疾病模型；卫生物品用完无补货入口。
- `life_share_qzone` 依赖平台登录态，且未在所有平台长测；生图 API 默认关闭需自填 `[qzone_image]`。
- Minecraft 进其他服务器未实现；ComputerProvider adapter、视频候选发现、部分 UI 面板等仍是后续。
