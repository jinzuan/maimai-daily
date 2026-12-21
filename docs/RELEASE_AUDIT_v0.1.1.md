# v0.1.1 发布审计（睡眠系统更新）

日期：2026-12-21。来源：内部 900.36.0 的脱敏公开快照。v0.1.0 tag/release 保持不动，本次公开发布 v0.1.1。同日按用户要求把午休20–40分钟修正（内部900.36.1）合入同一 v0.1.1，并重打同 tag/资产；不另立公开号。

## 本轮范围

- 新 `maimai_daily/sleep_system.py`：夜睡 90min/午休40min（建议20–40、默认30）周期、REM 20% 偶发梦、打盹阈值、醒来风格；
- `LifeState.sleep` 新字段（kind/stage_index/stage_until/cycle/rem_count）；`LifeState.last_dream/dream_count/last_wake_at`；旧字段默认兼容；
- `LifeState.sleep_progress`/`start_doze` 与 watcher 每30秒推进；`life_sleep` 加 doze、wake 风格；`life_status` 增困意/梦境提示；
- 梦只写 `last_dream`，不进 day_buffer/events/sleep_log/MemoryLedger；
- 版本：公开 0.1.1，内部 900.36.1（午休修正合入）；新增 `docs/SLEEP_SYSTEM_v0.36.md`。
- 不含私钥、真实 IP、token、私有路径、内部桥源码或测试夹具。

## 检查

- 全量：`python -m unittest discover -s tests -q` → **396 tests OK**（+7）。
- docs consistency + quality：14 OK；plugin 360 行内、函数≤120。
- public `python -m compileall -q maimai_daily plugin.py` OK；公开树 sleep smoke（night→rem_sleep）OK。
- 相对链接：0 缺失；`WORLD_GUIDE`（runtime 与 docs 镜像逐字相等）。
- manifest：`version=0.1.1`，`license=MIT`，`id=github.jinzuan.maimai-daily`；JSON可解析。
- 禁止文件 0；新文件里没有密钥/IP/昵称/私有路径。
- 全树扫描剩余 6 条白名单：AUTHORS 作者署名（有意，见作者表）、v0.1.0 审计中两条示例 SHA 与扫描里写的 `BEGIN PRIVATE KEY` 字样、gateway 里两处 `C:\` 默认 Node/SystemRoot 路径。非新泄漏。
- 顺手把 `docs/OBSERVER_ACCESS.md` 里2处旧昵称改为中性的“同出口的机器人”。
- zip 内容复扫（打包后）与发布资产 SHA 见 Release 说明。

## 未做/未验证

- 没有实际长期睡眠数据（只做单元测试+live部署后 12:22 自动 doze 观察）。
- 周期/阈值是固定软模拟；energy 作为困意代理；无真实 EEG；REM 做梦与否是随机。
- 现快照未把 `interrupt_sleep` 接到群消息/事件 hook（只有领域 API/测试）。


## 合入午休 20–40 分钟修正（仍 v0.1.1）

- 午休周期60→40分钟（浅10/深15/浅10/REM5）；自动午休45→30；life_sleep(start) 无 minutes 时白天30/夜480。
- 396 tests OK；live reload 12:36:24 loaded=29、manifest900.36.1。


## 同日追加：Stellaris 自助开关（副包 0.2.1）

- 12:05 她调 stellaris_status 失败：stellaris.exe 不在运行（Named Pipe 不存在），不是 DLL 损坏；手工 stl launch 可拉起。
- 网关新增 POST /v1/control（token+allow_write）start/stop；stop 局内先 auto_close 存档→回主菜单→关闭进程。插件新增 stellaris_power(action=start|stop)；副包版本0.2.1。
- bridge tests 17 OK；真实 start30s main_menu、new_game tiny/random→in_game、stop自动存、start→load_game最新→in_game、stop存档并关进程全通。
- 更新 WORLD_GUIDE/extras README：可选已有国家设计 / 自定义国家 / 读老档 / 走前 save或stop自动存。未新增泄漏；旧档被拒属版本/DLC不兼容。
