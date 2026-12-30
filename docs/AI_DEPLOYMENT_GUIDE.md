# 给 AI 的部署/运维指南（请逐条执行）

> 本插件（麦麦琐事）为免费开源的插件，至少此版本为免费开源提供的版本，由作者表（AUTHORS.md）所列作者开发维护。本插件作者的确在使用。免费插件，请勿转卖。开源地址：https://github.com/jinzuan/maimai-daily

你正在帮用户安装/更新/恢复 **麦麦琐事（Maimai Daily）实验版**。这是 AI 生成、人类只测了一部分的实验插件，数据安全比“装得上”优先。
**若用户担心数据安全：建议不要装这一版，等正式版。**

## 铁律（不要跳）

1. 只改插件目录、插件 `data_dir`、该插件的 `config.toml`。**绝不**打开/写入/删除 MaiBot 数据库（`*.db`/`*.sqlite*`）、其它插件数据、
   系统目录或用户家目录；不要 `rm -rf` 不加路径校验。
2. 做任何更新/恢复/迁移前，先**完整备份 data_dir + config.toml + 旧版代码**；备份路径写下来告诉用户，备份不放 data_dir 内。
3. `data_dir` 只能是**专用目录**：留空=插件目录/`data`（推荐），或绝对路径指向**新的空目录**。不能是根、home、插件目录本身、
   CWD、MaiBot 数据根、包含 `.db/.sqlite` 的目录、其它插件的目录。若启动报 `unowned_nonempty_data_dir` 或
   `data_dir_contains_database_files` → **停止**，换新空目录；不要删除/清空原目录。
4. 在停插件/停 MaiBot 时做文件级备份/替换；操作后必须看日志和 `life_status` 再报告成功。不要声称“已完成”而不验。
5. 默认 `enabled=false`、`self_service=false`、`admin.enabled=false`；只开用户明确要的，不要公开 admin/observer，不要把 token/配置/备份发到
   GitHub/聊天。遇到 “是否要开 admin/self_service” 请让用户确认。

## 0. 先分清路径

- **PLUGIN_DIR**：MaiBot 插件目录里的本插件根（含 `plugin.py`、`_manifest.json`）。不要与 MaiBot 源码目录混。
- **DATA_DIR**：看 `config.toml` 的 `plugin.data_dir`；空=> `PLUGIN_DIR/data`。要绝对/专用。
- 备份目录 `BACKUP_DIR` 放在别处（日期戳）。
- 绝不把 `config.toml`、token、data_dir 当 public 文件提交。

## 1. 安装（新装）

1. 读 README / CHANGELOG / `_manifest.json`；确认目标版本与清单一致，用户同意这是实验版。
2. 把原 MaiBot 数据/现有插件做整机备份（至少 MaiBot data 目录 + 插件配置）——不是只备本插件 data_dir。
3. 获取经确认的安装包，核对来源、版本和 SHA256。未发布的本地候选包只供隔离测试。解压到一个**新**的插件目录（不要覆盖已有所有插件的数据）。
4. 复制 `config.example.toml` → `config.toml`：`enabled=false` 开始；`data_dir` 留空或指向新空目录；
   `llm.mode=inherit_host`（推荐）；`targets.stream_ids` 只填用户明确允许的聊天流。别填 `admin.enabled` 除非用户同意。
5. 重载 MaiBot/插件，日志应 loaded、没有 Traceback；查 `data_dir/.maimai-daily-data` 标记已生成；再让模型调 `life_status`（应能读到模拟状态）。
6. 只确认读路径 OK 后，用户才把 `enabled=true`。别用真实关键数据/他人存档来试。

## 2. 更新

0.1.5 公开包的根清单应写明 `github.jinzuan.maimai-daily` 和 `0.1.5`。旧包若使用不同 ID，先核对实际运行的插件和数据位置，避免两份插件同时写入。需要补读时检查宿主是否授予 `message.get_by_time_in_chat`，并核对 `targets.stream_ids`。

**从 0.1.4 升级**。插件 ID 和存档目录不变。更新前确认群聊允许将旧消息摘录交给宿主和模型。只配置一个目标时，已有历史权限会用于自动晨起预览。若不同意，请在启用前撤销历史权限，这也会停用手动补读。详见[数据安全说明](DATA_SAFETY.md)。

**从 0.1.3 升级**。旧发布包的清单可能写着 `900.84.15`。如果宿主按插件 ID 管理目录或授权，自动更新可能无法识别新包。停机备份后，先把旧代码移出宿主扫描范围，确认新插件使用原有专用存档路径。若原来使用默认的 `data/`，请保留完整目录与隐藏标记。核对新的插件 ID、权限及配置，只启动一个实例。若启动后显示空白生活记录，请停机检查路径，保留旧备份。

1. 读 `CHANGELOG`；备份 DATA_DIR/`config.toml`/旧 `plugin.py`+`maimai_daily/` 到 `BACKUP_DIR`（包名带日期）。
2. 停插件/停 MaiBot（或用户确认低风险时再热更），**只替换代码**（`plugin.py`、`maimai_daily/`、`manifest`、文档），
   不覆盖 `config.toml`，不动 DATA_DIR。不要“新装删旧数据”。
3. 启动；日志 loaded；调 `life_status` / 看 `life_state.json` 正常。若数据结构升级，先看迁移说明；**先备份再迁移**。
4. 更新失败：按第 4 节回滚旧 code + 旧 data 备份，并告诉用户 log 关键行。

## 3. 恢复备份 / 崩溃后

如出现 `paired_life_world_restore_required`、`missing_saved_file` 或读取错误，请先检查存储挂载、读写权限和文件清单。保留崩溃现场的临时文件和备份，不要清空目录重试。

1. 先停插件/停 MaiBot；保存**当前**损坏状态到 `BACKUP_DIR/current-...`（别直接覆盖，以便取证）。
2. 从最近的可信备份恢复**整个** data_dir（含 .maimai-daily-data）和对应 config/旧代码；不要只挑一个文件拼。
3. 确认 `life_state.json`/`world_state.json` 是合法 JSON；启动；看 loaded，不要 Traceback；调 `life_status` 验证。
4. 若还失败，不要连试多个备份覆盖；把日志和文件清单给用户/上游 Issue。

## 4. 回滚

- 回滚=旧代码（plugin+maimai_daily+manifest）与**当时** data_dir 备份一起回退（配对），不能拿旧 code 配新数据。
- 步骤同恢复；重启后验证 `life_status` 和日志。告诉用户回滚到了哪个日期/备份。
- 不要修改已发布 GitHub Release/Tag；本地回滚即可。

## 5. 迁移 data_dir / 换机

1. 停插件；旧 DATA_DIR 做完整备份。
2. 新建一个空目录（绝对路径）；把**旧 DATA_DIR 的全部文件**（含 .maimai-daily-data）复制进去，不要删旧；
3. 改 config `plugin.data_dir` 为绝对新路径；启动；验证标记、life_state、`life_status`；
4. 保留旧目录/备份至少到用户确认。若启动报“unowned_nonempty_data_dir”：检查是不是复制漏/指错目录，别清空原目录。
5. 换机同样：带着 data_dir+config（config 含密钥要安全传输，不要贴公开聊天）。

## 6. 完整卸载

1. 停/禁用本插件（MaiBot 配置或宿主 UI）。
2. 再次备份 `DATA_DIR` 与 `config.toml`（只留用户要留的）。
3. 删除插件目录（仅是这个插件目录）；**不要**删 MaiBot 的数据库/插件 data 根/其它插件。
4. 问用户 DATA_DIR 要不要保留（默认保留归档）；若要删，按绝对路径校验后只删 DATA_DIR，不碰它的父目录。
5. 检查 `data_dir` 外有没有残留 `.tmp`？不要广泛删。最后告诉用户已卸载什么/保留了什么和备份在哪。

## 7. 常见报错

| 错误 | 处理 |
|---|---|
| `data_dir_contains_database_files` | 该目录有 DB 文件，说明选错；**不要删**。改指向新空目录或用户确认的专用目录。 |
| `unowned_nonempty_data_dir` | 目录非空且不是本插件数据/标记；**不要清空**。请用户指定新的空目录；若确是本插件旧数据，先备份并确认 `life_state.json`。 |
| `unsafe_data_dir` | data_dir 指到根/home/插件目录/CWD；改成专用目录。 |
| data_dir_not_directory | 当前值为文件；改目录。 |
| 插件载入失败 | 看 MaiBot 日志 Traceback；恢复 backup 旧组合；不要删除数据。 |
| `life_status` 报错但 loaded | 不继续；保留日志与 data 备份，报告给 Issue。 |

## 8. 对用户报告时必须包含

- 改动前备份路径（不写敏感配置内容）；当前 DATA_DIR 与版本；执行了哪些步骤；loaded / `life_status` 的结果；
- 没做的/风险点（尤其没有实测过的模块）；下一步建议。别把 secret、token、真实 IP 写进 Issues。
