# Third-Party Notices

本仓库的代码/文档采用 MIT（见 LICENSE）。

- **运行时不包含**第三方源码；`maimai_daily` 只有 Python 标准库 + 宿主提供的 `maibot_sdk`。
- **MaiBot** 宿主及其 Plugin SDK 是外部项目，不随本仓库分发。MaiBot 上游为 GPL-3.0，插件仓库为 MIT 体系；许可合规请依上游说明自行判断。
  https://github.com/Mai-with-u/MaiBot
  https://github.com/Mai-with-u/maibot-plugin-sdk
  https://github.com/Mai-with-u/plugin-repo
- **可选副包** `extras/stellaris_bridge` 需要 Yidhar **stellaris-mcp**（MIT，非官方）与 stl 启动器；它们的代码/游戏不随本仓库分发。
  https://github.com/Yidhar/stellaris-mcp
- **Open-Meteo**：可选的天气数据 HTTP API；不启用时不请求。使用受其条款约束。https://open-meteo.com/
- **营养参考**：WHO healthy diet、NIH ODS、中国 DRIs 2023 公开解读；仅量级参考，非个体化医疗/营养建议。
  https://www.who.int/news-room/fact-sheets/detail/healthy-diet
  https://ods.od.nih.gov/HealthInformation/nutrientrecommendations.aspx
- **审计工具**（仅开发，不运行）：vulture https://github.com/jendrikseipp/vulture

更完整说明和「没有开源的外部接口」见 docs/OPEN_SOURCE_STACK.md、docs/EXTERNAL_INTERFACES.md。
本仓库没有复制第三方代码；若后续发现参考/复用，将按项目/作者/许可/范围补记在此。
