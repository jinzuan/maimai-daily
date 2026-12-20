# AI agent 指路（README 先读）

本仓库是 **AI 生成、人工只做过部分测试的实验性 MaiBot 插件**。修改/部署/评审前：
1. 读 `README.md`（免费开源声明、实验假设）、`docs/DATA_SAFETY.md`、`docs/AI_DEPLOYMENT_GUIDE.md`。
2. 读 `docs/AI_GUIDE.md`（红线、代码地图、固定动作）与 `docs/EXTENSION_REFERENCE.md`（真实接口/扩展点）。
3. 不把 `data_dir` 指到 MaiBot 原始数据库/其它插件/系统目录；不要提交 config.toml/密钥/IP/token。
4. 改完跑 `python -m unittest discover -s tests -q`；不要伪造验证。
