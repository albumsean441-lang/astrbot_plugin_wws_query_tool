# astrbot_plugin_wws_query_tool

> 一个 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 插件，以 **LLM 工具（Function Calling）** 形式向主 AI 提供战舰世界 (World of Warships / WoWs) 的数据查询能力，并附带 WEBUI 可视化面板。

## 这是什么

本插件**不提供聊天指令**，而是把战舰世界的数据查询能力注册为一组 **LLM 工具**。当用户在对话中提到战舰世界相关内容（如"查一下某某玩家的战绩"、"岛风是什么船"、"XX 公会有多少人"），主 AI 会**自动判断并调用**对应的工具获取数据，再用自然语言组织回复——就像 AI 在查询一个战舰世界游戏数据库。

AI 看到的工具说明（由插件 docstring 提供）包含：工具是做什么的、什么情况下该用、需要什么参数、以及工具之间的协作关系（例如先搜玩家拿 account_id，再查战绩）。

## 提供的 LLM 工具

| 工具名 | 作用 | 关键参数 |
|---|---|---|
| `wows_search_player` | 按昵称前缀搜索玩家，获取候选列表与 account_id | `nickname` |
| `wows_get_player_info` | 按 account_id 查询玩家完整战绩（PVP/Rank 胜率、场均伤害、击杀等） | `account_id` |
| `wows_get_player_ship_stats` | 查询玩家各船只的战绩统计（可指定单船或全部） | `account_id`, `ship_id`(可选) |
| `wows_search_ship` | 按名称搜索船只百科（等级/国籍/类型/血量/射程/隐蔽等参数） | `keyword` |
| `wows_search_clan` | 按名称或标签搜索公会，返回详情与成员 | `name` |

工具间的典型协作链路：
```
玩家昵称 → wows_search_player → account_id → wows_get_player_info（整体战绩）
                                              → wows_get_player_ship_stats（船只战绩）
船名     → wows_search_ship → ship_id ↗
```

## WEBUI 面板

除 LLM 工具外，插件还提供一个可视化面板：在 AstrBot 管理后台 → 插件管理 → 本插件详情 → Pages 中打开「WoWs 战绩查询」，可直接进行玩家、船只、公会的图形化查询，与 LLM 工具共用同一套后端 API 与 WG API 客户端。

## 配置

在 AstrBot WebUI → 插件管理 → 本插件 → 配置中填写：

| 配置项 | 说明 | 默认值 |
|---|---|---|
| `wg_app_id` | Wargaming API Application ID（必填，可事后填写） | 空 |
| `region` | 游戏区服：asia / eu / na | asia |
| `language` | 返回数据语言 | zh-cn |
| `request_timeout` | 请求超时秒数 | 10 |
| `cache_ttl` | 百科数据缓存时长秒数（0 不缓存） | 3600 |

`wg_app_id` 留空时插件正常加载，但所有查询工具会返回"未配置"提示；填写后无需重启，下次调用自动生效。

### 获取 WG Application ID

1. 访问 https://developers.wargaming.net/ 并登录 Wargaming 账号
2. 进入 https://developers.wargaming.net/applications/ 点击 Add application
3. 选择 **Standalone application** 类型，填写应用名称
4. 复制获得的 Application ID 填入插件配置

## 安装

将本插件放置于 AstrBot 的 `data/plugins/astrbot_plugin_wws_query_tool/` 目录下，重启 AstrBot 或在 WebUI 中重载插件。AstrBot 会自动安装 `requirements.txt` 中的依赖（aiohttp）。

## 技术说明

- 通过 `@filter.llm_tool` 装饰器注册 LLM 工具，docstring 作为给 AI 的工具说明
- 工具返回文本字符串进入 LLM 上下文，由 AI 组织最终回复
- WEBUI 基于 AstrBot Plugin Pages 机制，无需额外端口，复用 Dashboard 认证
- 使用 `aiohttp` 异步请求 WG API，支持速率限制处理与错误码处理
- 百科数据支持内存缓存以减少 API 调用

## 相关文档

- [AstrBot 插件开发文档](https://docs.astrbot.app/dev/star/plugin-new.html)
- [AstrBot LLM 工具指南](https://docs.astrbot.app/dev/star/guides/ai.html)
- [WG API 文档](https://developers.wargaming.net/reference/all/wowps/)

## License

见 [LICENSE](./LICENSE)
