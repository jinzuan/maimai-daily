# v0.1.3 补丁审计（2026-12-25）

v0.1.2 的补丁：外卖到点提醒 / 待取外卖可见 / 观测站运行状态。来源内部 900.84.6 的脱敏快照；v0.1.2 tag/release 保留不改。

## 修了什么

- 12-24 23:06 `food_purchase`（鸡蛋×2，via=takeout）到点，但 `_nudge_due_world_timers` 在 quiet 时段直接 return，提醒被压到早8点；`life_food list` 只列库存、不含 pending purchase，她以为没得吃，01:19把番茄吃完、satiety 0.008。
- `_nudge_due_world_timers` / `_maybe_commitment_followups` 去掉 quiet 门：她自己的到点事件/约定，醒着就提醒；睡着仍不叫。share/outreach/idle 等社交类 quiet 保持。
- `life_food list` 的 `pending_purchase`（ready/remaining_minutes/claim_payload）+ content；`world_guide`、工具描述同步提示。hunger_rescue 文案改成先看 list/待取外卖。
- 新增 `runtime_health.py`：读取 MaiBot `logs/app_*.jsonl` 尾部，解析 NapCat 心跳 online/good/age（QQ掉线/心跳超时告警）、近30分钟余额/402 报错和 warn/error 计数，接进 `snapshot.runtime` 与 observer 顶部状态条。只输出固定文案和计数，不暴露日志原文。
- 同类审计：枚举了所有 `is_quiet_hour` 调用；除 world due 与 commitment followup 两处到点事项外，其余是社交/分享/idle/summary 的故意静音。核对 due_hints（wake/activity/bedtime/next_thought）均不带 quiet 错杀。

## 验证

- 全量 **556 tests OK**；新增 `test_v0846_takeout.py`、`test_v0846_runtime_health.py`，并更新 due_timers / followup quiet 断言（now 到点穿透 quiet，sleep 仍静音）。
- 900.84.6 live：01:49:20 loaded=27；01:49:50 补发过期鸡蛋提醒；01:50:07 list 显示“待取外卖：鸡蛋2份已到点”；01:50:16 成功“取到了2份鸡蛋”；01:51 satiety 0.2。
- runtime_health 实测：QQ online（心跳9.7s）；近30min余额错误0、warnings10、errors0；snapshot.runtime 已接。2026-12-23 20:13-20:52 的 embedding 402 已不在30min窗口内（需自行核对余额）。
- 公开树 compileall/链接/脱敏扫描同 v0.1.2；无 tests、无私生活费、无内部地址。

## 已知

- QQ/余额依赖日志：若主程序日志路径不同，运行状态会显示 unknown（可用 MAIBOT_LOG_DIR 环境变量指定日志目录）。
- quiet 改变只作用于有明确到点记录的事项，未放宽社交类提醒。


## 同日追加（仍 v0.1.3 / 内部900.84.7）

- 分享提醒自适应 share_reminder_pace：0条/24h没发→45分、门槛−.15、扣.05；1条→90分基准；2条→180分/门槛+.08；3+→270分/门槛+.15；24h内发过算1。
- 生蛋/生肉 taste 改生腥（不再“蛋香嫩滑”）、raw mood_gain 0；life_food missing_ingredient/not_enough_food 加 hint。
- 559 tests OK；公开树重新生成同版本0.1.3 zip（重打 tag/Release 资产，尚未被插件中心收录）。


## 同日续补（仍 v0.1.3 / 内部900.84.8）

- 睡前窗：褪黑素目标21–23→0.50，circadian_sleep_window 21:00起night，bedtime_due 21–23且每小时≤1次轻提醒（文案非强制）。原21–22实际melatonin仅0.057、sleepiness64–67；改后21点困意越过“很困”线更早。
- 562 tests OK（+3 sleep window tests）。


## 同日再补（仍 v0.1.3 / 内部900.84.9）

- 12-25 04:02–14:34 在共用卫生间10.5h：腹泻3次、打盹3轮，期间未尝试离开；13:46被群友问后才在14:33去试 enter home。
- 新增 scene_dwell_seconds + _maybe_bathroom_stay_nudge：awake 且 bathroom≥45min 每小时最多轻提醒1次；睡着不发、不强制。564 tests OK。


## 再补（仍 v0.1.3 / 内部900.84.10）

- 900.84.9只提醒awake≥45min，没赶上18:34 doze→18:44 sleep；她在厕所睡到02:44。根因：_auto_doze_due不看地点。
- 现在 bathroom 禁用自动doze（sleep_progress allow_auto_doze=False），低能量≤.26 先提醒回家再life_sleep（30min冷却）；566 tests。


## 再补（仍 v0.1.3 / 内部900.84.11）

- 02:45醒后<30s再life_sleep绕过30s watcher轮询→睡回10:45；现life_sleep start/doze在bathroom被拒。
- 16:03她吃1g过期小青菜（spoil2.0, edible=false）后food_sickness；先前cook8/improvise4/buy7/defs6因变质食材失败。hunger_rescue/list/amount文案修，568 tests。


## 再补（仍 v0.1.3 / 内部900.84.12）

- 自适应把门槛降到.30后，build_share_nudge仍用旧q_min .45判断说说入口→12:16提醒没提说说；nudge再-.05→.269<.30卡死。
- 传实际threshold；没发档门槛.18/45min/扣.02；569 tests。


## 再补（仍 v0.1.3 / 内部900.84.13）

- 12-25 16:02她 buy def_id:"food_16"→not_found；12-26 .11后已成功买beef_noodle 4次。现 buy def_id 接受库存id/菜名别名，未知→defs菜单提示。571 tests。


## 再补（仍 v0.1.3 / 内部900.84.14）

- 05:01 sleep_catchup提示已发但被买早餐打断，之后不再提；现按wake每小时重提醒，life_sleep_unread成功调用→resolved。573 tests。


## 再补（仍 v0.1.3 / 内部900.84.15）

- 11:57 life_sleep_unread 三次空但数据库窗内85条；根因 manifest 漏 message.get_by_time_in_chat capability。补能力+失败可见，574 tests。
