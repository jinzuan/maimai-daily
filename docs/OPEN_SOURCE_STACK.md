# 开源方案与依赖标注

本仓库代码/文档为 MIT。以下为**使用或参考过的上下游**——不代表本仓库打包了它们的代码。

| 名称 | 用途 | 是否随本包 | 许可/说明 | 链接 |
|---|---|---|---|---|
| MaiBot | 插件宿主、`maibot_sdk` | 否 | **GPL-3.0**（上游）；宿主安装/使用受上游许可约束 | https://github.com/Mai-with-u/MaiBot |
| MaiBot Plugin SDK / 文档 | 插件 API、manifest 规范 | 否（由宿主提供） | **LGPL-3.0**（上游）；文档链接 | https://github.com/Mai-with-u/maibot-plugin-sdk |
| MaiBot plugin-repo | 插件中心收录规则 | 否 | 该仓库 MIT；各插件自己的许可 | https://github.com/Mai-with-u/plugin-repo |
| Yidhar stellaris-mcp | 群星原生桥/MCP（可选副包的前提） | 否 | MIT；**非官方**，与 Paradox 无关联 | https://github.com/Yidhar/stellaris-mcp |
| stl 启动器（stellaris-launcher） | 以 DLL 插件方式启动群星 | 否 | 见 Yidhar 上游 | https://github.com/Yidhar/stellaris-mcp |
| Open-Meteo | 可选天气 HTTP 数据 | 否（服务） | 免费 API，使用受其条款约束 | https://open-meteo.com/ |
| WHO healthy diet | 营养参考值 | 否（仅参考） | WHO 公开资料 | https://www.who.int/news-room/fact-sheets/detail/healthy-diet |
| NIH ODS | 营养素参考 | 否（仅参考） | 美国政府公开资料 | https://ods.od.nih.gov/HealthInformation/nutrientrecommendations.aspx |
| 中国 DRIs 2023 | 营养素参考（公开解读） | 否（仅参考） | 公开资料；不是医疗建议 | 公开科普文章 |
| Python 标准库 | 运行时 | 否（环境自带） | PSF License | https://docs.python.org/3/license.html |
| vulture | 内部代码审计（不参与运行） | 否 | 见上游 | https://github.com/jendrikseipp/vulture |

- 运行时 import 扫描：除宿主 `maibot_sdk` 外，只有 Python 标准库。
- 没有复制第三方源代码到本仓库。**如果以后发现参考了别人的实现，请在 `THIRD_PARTY_NOTICES.md` 逐项补上**。
- MaiBot 为 GPL-3.0；本插件是独立仓库的 MIT 插件。许可兼容性请自行评估，这里不提供法律意见。
- 营养参考是成人女性 DRI 的量级近似（中国 DRIs 2023 / NIH / WHO 的公开常见值），不是个体化处方或诊断。
