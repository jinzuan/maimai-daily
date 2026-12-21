# v0.1.2 发布审计（午休 20–40 分钟修正）

日期：2026-12-21。v0.1.1 之后的公开小修；保留 v0.1.1 tag/release，不改写。

## 改动

- `NAP_CYCLE` 60→40min：浅10 / 深15 / 浅10 / REM5。
- `AUTO_NAP_MINUTES` 45→30；`default_sleep_minutes(now)`：life_sleep start 不填分钟时白天默认30（夜里480）。
- `life_sleep` 描述写“午休建议20–40分钟”；WORLD_GUIDE / README / SLEEP_SYSTEM 文档同步。
- 版本：公开 0.1.2，内部 900.36.1；测试仍396。

## 发行前检查

- 主仓 `python -m unittest discover -s tests -q` → **396 tests OK**（测试改为新nap边界：REM at35min；auto_minutes nap=30）。
- docs consistency + quality 14 OK；public `compileall` OK。
- 相对链接0缺失；WORLD_GUIDE runtime==docs；禁止文件0。
- 全树/zip 扫描无新增敏感：沿用v0.1.1白名单（AUTHORS署名等）；无真实IP/密钥/私有路径。
- 已上 live：12:36:24 loaded=29、失败0、manifest900.36.1；当前已开始的旧午休不追改。
- 本修订只改午休时长常量与文案，无新网络/权限/数据路径。

## 未做

- 没有重新长测；只跑单元测试+live reload观察。
- 午休为软模拟，不代表真实睡眠医学建议。
