# 怎样进入 MaiBot 插件中心（已提交 #2098，valid-ready，等维护者批准）

依据 Mai-with-u/plugin-repo 的 `CONTRIBUTING.md`（2026-12-20 读取）：
https://github.com/Mai-with-u/plugin-repo/blob/main/CONTRIBUTING.md

## 前置条件

- 仓库根目录有 `_manifest.json`（manifest v2）、`plugin.py`、`LICENSE`、`README.md`。
- **仓库根目录不能有 `config.toml`**（请用 `config.example.toml`，并把 `config.toml` 放 `.gitignore`）。
- 仓库必须公开；`_manifest.json` 的 `urls.repository` 是公开 GitHub HTTPS 地址。
- 提交前必须有至少一个 **GitHub Release**（正式发布，不是草稿/只有 tag；GitHub 自动源码包即可）。
- Release 的 Tag/版本要与对应提交的 `_manifest.json` version 一致（三段式，如 `0.1.0`）。
- 必需字段：`manifest_version`、`id`、`version`、`name`、`description`、`author{name,url}`、`license`、`urls`、`host_application`、`sdk`、`capabilities`、`i18n`。`license` 要与仓库 LICENSE 一致。
- `id` 建议稳定唯一（如 `github.用户名.插件名`）；不要用空格/路径字符。

## 提交步骤

1. 推公开仓库；在 GitHub 创建 Release `v0.1.0`（对应本次 commit；manifest version=`0.1.0`）。
2. 打开 https://github.com/Mai-with-u/plugin-repo/issues/new/choose ，选 **Add Plugin / 添加插件**。
3. 填插件 ID 和公开仓库地址，提交 Issue。
4. 等待 CI 自动读 manifest 校验；通过后维护者审核，使用 `/approve` 会加入插件中心。
5. 后续版本：保持同一 `id`，改 manifest 三段式 version → commit → 新 Tag/Release → 等版本审核/自动收录。
   已收录版本的 tag/commit 不能动；修复发新版本。

## 本仓库当前状态

- 已准备：根目录 `_manifest.json` v2 + `plugin.py` + `LICENSE` + `README.md`，无 `config.toml`；`id=github.jinzuan.maimai-daily`，version=`0.1.0`。
- 待完成：首次 GitHub Release 与实际 Issue 提交；**还没有提交**，也没有得到插件中心审核。
- 计划：Release 完成后可按上面步骤提交；是否通过由 CI/维护者决定，不保证。
