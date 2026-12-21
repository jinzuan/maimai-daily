# 睡眠系统 v0.36（公开 v0.1.1；v0.1.2 修正午休）

> 目标：睡眠不是一条“定时灯”，而是会自己往前走的身体节律：夜睡有周期、REM 偶发做梦、困了打盹、困极会睡着、醒来有缓有急。
> 全部是软模拟，不是脑电/医疗测量。

## 状态字段（LifeState.sleep）

| 字段 | 含义 |
|---|---|
| `stage` | `awake` / `dozing` / `light_sleep` / `deep_sleep` / `rem_sleep` |
| `kind` | `night` 夜睡 / `nap` 午休（还有 `doze` 只作为 sleep_log 的标记） |
| `started_at` / `stage_until` | 本次睡眠开始；当前阶段结束的时间 |
| `stage_index` / `cycle` / `rem_count` | 周期内位置（0..3）、完成的周期数、进入 REM 次数 |
| `expected_wake_at` / `quality` | 原定醒来的时间 / 睡眠质量 |

`LifeState` 另有 `last_dream`（`{ts,text,kind}`）、`dream_count`、`last_wake_at`。旧存档缺这些字段时用默认值，不需要写迁移器。

## 正常生理周期（无事件打断时）

`maimai_daily/sleep_system.py` 的固定软模拟周期：

| kind | 一个周期 | 浅睡 | 深睡 | 浅睡 | REM |
|---|---:|---:|---:|---:|---:|
| night 夜睡 | 90 min | 0–25 | 25–60 | 60–78 | 78–90 |
| nap 午休 | 40 min | 0–10 | 10–25 | 25–35 | 35–40 |

- 午休建议 **20–40 分钟**（不填分钟时白天默认 30）；自动打盹→睡着也按默认 30。
- `start_sleep(now, expected_wake_at, stage="light_sleep")`：按 expected 时长分 kind（≤180 分钟或 11–18 点的长白觉→ nap，其余→ night）；默认从浅睡开始。也可以传入 `deep_sleep`/`rem_sleep` 作为起始阶段（兼容旧调用）。
- `watcher` 每 30 秒（`advance_needs` 之后）调用 `svc.sleep_progress()`：当 `now >= stage_until` 就进入下一阶段；REM 结束后 `cycle += 1` 回到浅睡。没有事件打断就一直循环。
- `wake_up` 记录 `sleep_log` 的 `kind`、`wake_style`。`sleep_regularity` 只算 `night` 主睡，nap/doze 不拉低作息规律度。
- `interrupt_sleep` 的规则：浅睡 / REM / 打盹可以被打断醒（醒来 style=startled）；深睡只记扰动，`force=True` 才醒。**当前快照没有接消息事件自动调用它**（没有 hook），只是一条可用的领域 API。

## REM 偶发做梦

- 只有 **night** 睡眠、每次进入 REM 时掷一次：`DREAM_CHANCE = 0.20`。午休的 REM 不做梦。
- `make_dream(rng)` 从内置短句池组合一句梦（“梦见自己…”）；它只是虚构体验，**不是事实**。
- 梦只写到 `LifeState.last_dream` 和 `dream_count`。**不会**进 `day_buffer`、`events`、`sleep_log`、`MemoryLedger` 或每日小结（不会自动成为记忆）。
- `life_status` 会显示 `last_dream` 并提醒模型：可以 `life_daynote_add(text=..., source="dream")` 记到当天小本本、也可以在群里自然说、也可以不记。**要不要记/说由模型自己选**。
- `_sleep_status_bits` 负责把困意和梦境提示拼进 life_status；`lifeprivacy.VISIBLE_STATUS_KEYS` 已放行 `sleepiness/sleepiness_state/sleep_kind/last_dream`。

## 打盹与困极入睡

- 困意显示用 energy 的补数：`sleepiness = 100 - 100*energy`（只是可观测的代理，不是医学睡眠压）。
- 醒着时每 30 秒判定：
  - `energy ≤ 0.26` 且没有活动 → 进入 `dozing`（打盹）；有活动不会自动打盹。
  - `energy ≤ 0.12` → **再忙也撑不住**：清掉当前活动，进入 `dozing`。
  - 刚醒后 30 分钟内（困极的情况 10 分钟）不再自动打盹；避免立刻反复。
- 打盹 10 分钟后没人管（`stage_until` 到点）→ 自动进入 `light_sleep`；按当前时段给 `kind`（11–18 点 nap，否则 night）和 auto 的 expected_wake（nap 30 分钟 / night 480 分钟）。
- 模型也可以 `life_sleep(action="doze")` 主动打盹；打盹中 `life_status` 的阶段是“打盹中”。
- 打盹被 `wake_up` 时记为 doze 的 short log，不算主睡、不参与规律度。

## 醒来方式

- `wake_up(..., wake_style="slow"|"startled")`：
  - `slow` = 缓慢醒来；`startled` = 突然惊醒。
  - `DailyService.wake_up()` 醒着时随机风格：`startled` 18%，其余 `slow`；`interrupt_sleep` 用 startled。
  - 结果放到 `sleep_log[-1]["wake_style"]`、事件参数、`life_sleep(action="wake")` 的 `wake_style` 返回与文案里；恢复量不改（软模拟不惩罚style）。
- `sleep_progress` 不自动叫醒：仍由 `wake_due` 提示模型决定 `wake` 或 `snooze`（原来的自由保留）。

## 测试

新增 `tests/test_sleep_system_v036.py`（7 条）：夜睡93? cycle、REM dream 不入 day_buffer/events、nap REM 不梦、打盹阈值/强制/活动清场、style 与 REM 中断、规律度忽略 nap、status白名单、save/load 新字段。**总测试 396，OK**（`python -m unittest discover -s tests -q`）。

## 局限

- 90/60 分钟与阈值是固定常量，不分个体/年龄/人设；**只是一个能自洽运行的软模拟**。
- energy 同时是“精力/困意”的代理；没有独立睡眠债/昼夜节律相位模型。以后可加 `sleepiness` 或 Profile 参数。
- 梦境是通用短句池，不由模型生成内容；模型只决定是否把它记到小本本或分享。
- REM 20% 是运行时随机，不是可复现的保证；测试用受控 RNG。
- 没接消息 hook：`interrupt_sleep` 目前只有 API/测试，没自动被群消息调用。
