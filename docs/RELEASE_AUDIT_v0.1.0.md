# v0.1.0 脱敏审查记录（两轮）

日期：2026-12-20。目的：公开首版不能带出密钥、真实 IP/域名、账号、私有路径或内部部署文档。

## 审查范围与方法

- 以当前内部快照 `900.35.1` 为来源，**新建干净树**，只拷 `plugin.py` + `maimai_daily/` 79 个 .py + `config.example.toml`，
  不带旧 git 历史、不拷内部 `docs/`(除新写的)/`tests/`/`site/`/`seed/`/`ui/`/`assets/`/运行数据。
- 文本正则：私有/公网 IPv4、个人标识（昵称、真实用户名相关串）、`*.work`私有域名、备案号、Windows 绝对路径、
  `ghp_`/`sk-`/`LTAI`/`BEGIN PRIVATE KEY`/`Bearer <真实 token>`、email。
- 禁止文件：根/子目录 `config.toml`、`token.txt`、`*.pem`、`*.key`、`.env*`。
- 链接检查：README/docs 所有相对链接必须解析；world_guide 与 runtime `WORLD_GUIDE` 文本一致；`compileall`。
- 测试：内部快照改动/文档一致性 `389 tests OK`（公开快照不携带私有 test fixtures，所以公开包不保证可重跑全部测试）。

## 第一轮（源码/文档初审）

- 命中并修复：`observer_ui.py` 的 ICP备案链接 href 在替换正文后仍残留 → 整段改为无链接的
  `© Maimai Daily contributors`。其余替换：带个人标识的电脑名/家目录→中性占位名；
  私有域名/品牌名→中性文字；`world_guide.py` 与 docs 镜像同步。
- 公开 manifest 改为 `id=github.jinzuan.maimai-daily`、`version=0.1.0`、MIT、仓库/Issue/文档
  url 全部指向新 GitHub 地址；author 去掉私人昵称。
- 源码 import 扫描：运行时除宿主 `maibot_sdk` 外全为 Python 标准库；无 copied 第三方源码。
- 重扫结果：0 敏感命中；URL 仅 GitHub / Open-Meteo / Python 文档 / MaiBot 文档；`e.net` 是 JavaScript 属性
  (`e.net`) 的假阳性。
- 发现：内部标签 d 前缀不兼容 MaiBot 严格 semver → 改用**大主版本**：内部 `900.x.y`、前沿 `800.x.y`、正式正常。
  当前内部 `900.35.1`；公开 `0.1.0`。

## 第二轮（插件包解压复审）

- 用 Python `zipfile` 打包公开树（README、LICENSE、_manifest、plugin.py、maimai_daily/、docs/、extras/）。
- **压缩包解压后再扫**内容与文件清单：
  - files 99（其中 text 97），bytes 328,791（第一次审计前包）
  - 禁止文件 0；zip 内容敏感命中 0（规则同上 + 白名单 GitHub 仓库 URL）
  - 相对链接0缺失；public `WORLD_GUIDE` == runtime `WORLD_GUIDE`；`compileall` 通过。
  - 初包 SHA256 `0477c4cc84f84b969f850319bc7b10669ec39d1814666289d2e083cc052f9ebe`
- 工具副包 zip（`extras/stellaris_bridge`→`stellaris-bridge-tool-0.2.0.zip`）8文件，禁止文件0，扫描0；
  初包 SHA256 `6ed2bad317d285f6ea552849eaa6494f300e75283e3dcd0897e3b30fb538ab67`。
- 本轮之后只新增本文件（审计记录）；最终 GitHub Release 资产另在 Release 说明附 SHA256。

## 未包含 / 公开边界

- 不含：内部部署文档/测试夹具/历史提交、私钥、token、真实服务器/内网地址、账号/昵称/备案号、私有域名页、
  VM/MC/群星 的私有桥源码与运行状态。仅留 `docs/EXTERNAL_INTERFACES.md` 的接口约定。
- 可选 Stellaris 副包**不含**游戏、Yidhar `stellaris-mcp`、Node、账号、token、宿主机私有路径；默认只读。
- 作者名改为通用 `Maimai Daily contributors (DSH-generated)`；真实反馈走 GitHub Issues。
- 已知风险：AI 生成、模拟数值非医疗、大量未实测；详见 README「测试与已知限制」。


## 补充：数据安全复核（同 v0.1.0 标签，发布前修订）

- 新增 `docs/DATA_SAFETY.md`、`docs/AI_DEPLOYMENT_GUIDE.md`，README 首段后加显著风险提示：先备份、有顾虑别用、等正式版。
- 新增 `maimai_daily/data_safety.py` 守卫：相对 data_dir 固定相对插件目录；拒根/home/CJS/插件目录/CWD（CWD）当数据目录；拒目录含 db/sqlite；拒非空且无本插件状态/标记的陌生目录；通过写 `.maimai-daily-data`。
  手工验证：空目录通过、陌生非空拒、sqlite 拒、相对路径落插件目录。
- config example：`data_dir=""` 推荐用插件内独立 data；文档强调绝不指向 MaiBot 原数据库/其他插件目录。
- 主仓 `389 tests OK`（quality gate 通过；plugin 360 行）。
- 补充后重扫（整个公开树与 zip 解压内容）：敏感命中 0、禁止文件 0；相对链接检查通过。最终包 SHA 见 Release notes。


## 补充：免费开源声明与许可

- 在 README、AI_DEPLOYMENT_GUIDE、WORLD_GUIDE、observer HTML、config.example、启动日志、manifest 加免费开源声明与开源链接（github.com/jinzuan/maimai-daily）。
- AUTHORS.md 恢复署名作者表（作者名单仅在该表）；这是有意署名，不是泄漏。其它文档正文不列个人账号。
- 新增 docs/LICENSE_NOTES.md：MaiBot 宿主 GPL-3.0、Plugin SDK LGPL-3.0、plugin-repo MIT；本插件 MIT（不是 MaiBot 同协议，也不是法律意见）。


## 最终修订（同日，下载前）

- 把通知软化为“免费插件，请勿转卖”，补“本插件作者的确在使用”；README 加“截至版本 token 消耗 3,096,015,660 tok”。
- 褪黑素 tau 0.7→2.5h 并加入模拟记录（避免 0.05↔0.68 瞬间跳）。
- 最终 zip 与 release asset 会随本修订重打；本文件不列最终 SHA（见 Release notes）。


## 补：观察层访问门（下载前）

- 从 nginx 一刀切 IP 规则迁到插件 gate：observer_block_ips 无 cookie → 302 假停服；host_key→HttpOnly cookie 放行宿主机。
- 新增 test_observer_gate（+1，共389 tests）；nginx 只透传 X-Real-IP；其它 IP 仍200。未含真实 IP/key。


## 补：插件图标

- 原创「生活线手账」图标：`assets/icon.svg` + `assets/icon.png`（512，alpha）；manifest 改 `local`、fallback `book-open`、background `#F6F0E0`。


## 补：拓展底座定位文档

- 新增 `docs/EXTENSION_BASE.md`（人格驱动的拓展底座）；README/AI_GUIDE/EXTENSION_REFERENCE/ARCHITECTURE 加上定位与边界（当前已实现 vs 未来 Profile/hook 提案）；无代码行为变更。


## 补：生活线是目的，外部扩展也是插件

- 更正定位：给麦麦一条自己的生活线本身是目的之一；VM/控制电脑/游戏/做图等外部扩展也是插件，为使生活线更贴合该机器人。


## 补：README 定位段精简 + 风险摘要

- 压缩定位段；补已查/仍未担保风险摘要（data_dir守卫、原子写、两轮脱敏、389 tests；跨文件无事务、AI 生成未实测、模拟值、观察层、外部桥不随包）。
