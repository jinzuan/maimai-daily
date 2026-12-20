# 数据安全审查（v0.1.0 公开快照）

## 结论

本插件是**实验版**，不能保证在所有部署上不损坏数据。它默认只写自己的 data 目录，但配置错误、磁盘/IO 故障、并发或未来的 bug 都可能导致数据丢失或损坏。**使用前请备份；有顾虑请不要使用，等正式版。**

## 我们查到什么（内部 900.35.1 快照）

- 写入目标：`LifeState`/世界/记忆/指标/守卫等只写在 `data_dir` 内（`life_state.json`、`world_state.json`、`memory.json`、
  `guardian.json`、`metrics_history.jsonl`、`watcher_dedupe.json` 等）；写入用 `*.tmp` + `os.replace` 的原子替换。
- **没有**导入/调用任何 SQLite 或 ORM，不直接读写 MaiBot 自己的数据库（例如 emoji 索引）；没有对其它插件目录/数据库的写入。
- 私有的 `self_extension` 只存提案/审计，**不执行模型代码**；`admin_config` 不允许改 `plugin.data_dir`。
- 内部真实部署的 data_dir 是一个独立子目录，上一级才是 MaiBot 自己的数据目录；该目录内未发现 `.db/.sqlite`。
- **但是**旧版 `data_dir` 若填相对路径，依赖进程 CWD；若有人把 `data_dir` 指到共享/其它插件目录，有可能混写/覆盖同名文件。
  现已补守卫（见下）。

## v0.1.0 的安全护栏

- 相对 `data_dir` 固定解析为“**插件目录**下相对路径”（不是 CWD）。
- 拒绝 `data_dir` = 文件系统根 / 用户 home / 插件目录 / 当前工作目录；也拒绝它是文件。
- 启动时如发现 data_dir 内有 `.db`/`.sqlite`/`.sqlite3` 文件 → 拒绝启动并报 `data_dir_contains_database_files`（不要删除那些文件，换一个新目录）。
- 如果目录非空、但没有本插件的状态文件（`life_state.json`/`world_state.json`）或标记 `.maimai-daily-data` → 拒绝，提示 `unowned_nonempty_data_dir`（避免误写陌生目录）。
- 通过后写 `.maimai-daily-data` 标记；首次请用**新的空目录**。测试过：空目录可；陌生非空/sqlite 目录拒绝；相对路径落插件目录。
- **仍建议** `data_dir` 留空（= 插件目录/data）或绝对路径指向专用目录；不要指到 MaiBot 数据根、`MaiBot` 数据库所在目录、别的插件目录。
- 备份/恢复/迁移/卸载规范见 `AI_DEPLOYMENT_GUIDE.md`。

## 还可能出问题的点（诚实说明）

1. 磁盘满、断电、进程被杀在两次文件替换之间：单个文件是原子的，跨文件没有事务，可能状态不一致。
2. 代码 bug/未来更新可能改错状态或字段；**发布/更新前请备份旧 code + data + config**。
3. 管理员/观察层如开启了公开或弱 token，可能泄露数据（默认关闭；不要 `observer_public=true` 又无防护地暴露）。
4. 私有外部桥（VM/MC/群星）可能做本包之外的事；不随包，也不受本包保证。主插件只读 `minecraft_session.json`，无此文件不影响。
5. 模型可影响模拟值（包括被提示词注入）；这是虚构数据，不是现实医疗、财务或身份判断。
6. 自动测试在内部通过≠在你的主机/版本上通过；请先试运行并备份。

## 最小备份清单

- **data_dir 整个目录**（当前状态/世界/记忆/历史 + .maimai-daily-data 标记）
- `config.toml`（含你的 token/密钥——只留本地，别上传）
- `_manifest.json` 与 `plugin.py`/`maimai_daily/`（旧版代码，回退用）
- 备份到**不同的磁盘/目录**，不要放在 data_dir 内或公开仓库。
