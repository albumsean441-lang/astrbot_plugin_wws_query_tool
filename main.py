"""AstrBot 插件：战舰世界 (World of Warships) 数据查询工具集。

本插件以 **LLM 工具（Function Calling）** 形式向主 AI 提供战舰世界数据查询能力，
AI 在对话中需要 WoWs 数据时会自动调用下列工具，就像查询一个游戏数据库：

- wows_search_player        按昵称搜索玩家，获取 account_id
- wows_get_player_info      按 account_id 查询玩家完整战绩
- wows_get_player_ship_stats 查询玩家各船只的战绩统计
- wows_search_ship          按名称搜索船只百科（参数/等级/国籍）
- wows_search_clan          按名称搜索公会并返回详情

同时提供 WEBUI 可视化面板（基于 AstrBot Plugin Pages），供用户在管理后台直接查询。

配置：WG Application ID 可事后在插件配置中填写，留空时插件正常加载但查询不可用。
"""
from __future__ import annotations

import asyncio
import datetime
import os
import sys

# 将插件目录加入 sys.path 以便导入同目录的 wows_api 模块
_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
from astrbot.api.web import error_response, json_response, request

from wows_api import DEFAULT_PLAYER_EXTRA, DEFAULT_SHIP_EXTRA, WowsAPIError, WowsAPIClient

PLUGIN_NAME = "astrbot_plugin_wws_query_tool"
PLUGIN_REPO = "https://github.com/albumsean441-lang/astrbot_plugin_wws_query_tool"


@register(
    PLUGIN_NAME,
    "albumsean441-lang",
    "战舰世界(WoWs)数据查询工具集：以 LLM 工具形式向 AI 提供玩家战绩、船只数据、公会信息查询能力，附带 WEBUI 面板",
    "0.2.0",
    PLUGIN_REPO,
)
class WwsQueryToolPlugin(Star):
    """WoWs 数据查询插件主类。

    通过 @filter.llm_tool 装饰器向主 AI 注册数据查询工具，
    AI 可在对话中自动调用，无需用户输入特定指令。
    """

    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.api_client: WowsAPIClient | None = None
        self._register_web_apis()

    async def initialize(self):
        """插件初始化：根据配置创建 WG API 客户端。"""
        self._build_client()

    def _build_client(self) -> None:
        """根据当前配置构建 WG API 客户端。API Key 为空时不构建，仅告警。"""
        app_id = self.config.get("wg_app_id", "")
        if not app_id:
            logger.warning(
                "[wws] 未配置 WG Application ID，查询功能暂不可用。"
                "请在插件配置中填写后再使用。"
            )
            self.api_client = None
            return
        try:
            self.api_client = WowsAPIClient(
                application_id=app_id,
                region=self.config.get("region", "asia"),
                language=self.config.get("language", "zh-cn"),
                timeout=self.config.get("request_timeout", 10),
            )
            self.api_client.set_cache_ttl(self.config.get("cache_ttl", 3600))
            logger.info(
                f"[wws] WG API 客户端已就绪 "
                f"(region={self.config.get('region', 'asia')}, "
                f"language={self.config.get('language', 'zh-cn')})"
            )
        except Exception as e:
            logger.error(f"[wws] 初始化 WG API 客户端失败: {e}")
            self.api_client = None

    def _ensure_client(self) -> WowsAPIClient:
        """获取可用的 API 客户端，必要时重建。"""
        if self.api_client is None:
            self._build_client()
        if self.api_client is None:
            raise RuntimeError("未配置 WG Application ID，请在插件配置中填写后再使用查询功能")
        return self.api_client

    def _register_web_apis(self) -> None:
        """注册 WEBUI 后端 API。路由必须以插件名前缀开头。"""
        routes = [
            (f"/{PLUGIN_NAME}/status", self.api_status, ["GET"], "检查配置状态"),
            (f"/{PLUGIN_NAME}/player/search", self.api_player_search, ["GET"], "搜索玩家"),
            (f"/{PLUGIN_NAME}/player/info", self.api_player_info, ["GET"], "查询玩家详情"),
            (f"/{PLUGIN_NAME}/player/achievements", self.api_player_achievements, ["GET"], "查询玩家成就"),
            (f"/{PLUGIN_NAME}/player/ships", self.api_player_ships, ["GET"], "查询玩家船只战绩"),
            (f"/{PLUGIN_NAME}/encyclopedia/ships", self.api_encyclopedia_ships, ["GET"], "查询船只百科"),
            (f"/{PLUGIN_NAME}/encyclopedia/info", self.api_encyclopedia_info, ["GET"], "查询百科信息"),
            (f"/{PLUGIN_NAME}/clan/search", self.api_clan_search, ["GET"], "搜索公会"),
            (f"/{PLUGIN_NAME}/clan/info", self.api_clan_info, ["GET"], "查询公会详情"),
        ]
        for route, handler, methods, desc in routes:
            self.context.register_web_api(route, handler, methods, desc)

    # ================================================================
    #  LLM 工具（Function Calling）
    #
    #  以下工具会被主 AI 自动调用。当用户在对话中询问战舰世界
    #  (World of Warships / WoWs) 相关数据时，AI 会根据每个工具的
    #  描述自行决定调用哪个工具、传什么参数，并将返回结果用于组织
    #  自然语言回复。插件本身不提供聊天指令，全部由 AI 自主调度。
    # ================================================================

    @filter.llm_tool(name="wows_search_player")
    async def wows_search_player_tool(
        self, event: AstrMessageEvent, nickname: str, region: str = ""
    ) -> str:
        """在战舰世界（World of Warships / WoWs）中按昵称前缀搜索玩家。优先查指定区服（或默认区服），未找到时自动跨服查询其他区服。
        何时使用：当用户想查询某个玩家的信息时，应先调用此工具获取 account_id 和 region。若用户未提供玩家昵称，应先询问。
        区服策略：可传入 region 指定区服（asia/eu/na）；不传则先查默认区服，未找到自动跨服查其他区服。
        返回内容：候选玩家的昵称、account_id 和区服。拿到后可调用 wows_get_player_info 查询完整战绩。

        Args:
            nickname(string): 玩家昵称或昵称前缀（至少 3 字符，从用户消息中提取）
            region(string): 区服（asia/eu/na），可选。不传则先查默认区服，未找到再跨服
        """
        try:
            client = self._ensure_client()
        except RuntimeError as e:
            return f"[查询失败] {e}"
        default_region = self.config.get("region", "asia")
        target = region.strip() if region and region.strip() else default_region
        # 先查指定/默认区服
        try:
            players = await client.search_player(nickname, limit=10, search_type="startswith", region=target)
        except WowsAPIError as e:
            return f"[查询失败] 搜索玩家失败：{e}"
        if players:
            lines = [f"[{target}] 找到 {len(players)} 个候选玩家："]
            for idx, p in enumerate(players[:10], 1):
                lines.append(f"{idx}. {p['nickname']} (account_id={p['account_id']}, region={target})")
            lines.append("提示：将 account_id 和 region 传给 wows_get_player_info 可查询完整战绩。")
            return "\n".join(lines)
        # 默认区服没找到，跨服查其他区服（仅当未指定 region 时）
        if not (region and region.strip()):
            other = [r for r in ("asia", "eu", "na") if r != target]
            async def _search(r):
                try:
                    return r, await client.search_player(nickname, limit=5, search_type="startswith", region=r)
                except WowsAPIError:
                    return r, []
            results = await asyncio.gather(*[_search(r) for r in other])
            all_players = []
            for r, ps in results:
                for p in ps:
                    all_players.append({"nickname": p["nickname"], "account_id": p["account_id"], "region": r})
            if all_players:
                lines = [f"默认区服({target})未找到，跨服查到 {len(all_players)} 个候选玩家："]
                for idx, p in enumerate(all_players[:10], 1):
                    lines.append(f"{idx}. [{p['region']}] {p['nickname']} (account_id={p['account_id']})")
                lines.append("提示：将 account_id 和 region 传给 wows_get_player_info 可查询完整战绩。")
                return "\n".join(lines)
        return f"未找到昵称以「{nickname}」开头的玩家。"

    @filter.llm_tool(name="wows_get_player_info")
    async def wows_get_player_info_tool(
        self, event: AstrMessageEvent, account_id: str, region: str = ""
    ) -> str:
        """按 account_id 查询战舰世界（WoWs）玩家的详细战绩，包括总场次、PVP 单人/双人/三人组队胜率与场均伤害、排位战绩、PVE/行动/公会战等分类数据。
        何时使用：当用户想了解某个玩家的整体实力、战斗数据、胜率、场次等概况时调用。
        重要：account_id 是纯数字 ID（如 2021222500），不是玩家昵称。若只有昵称，必须先调用 wows_search_player 搜索获取 account_id 和 region。
        返回内容：玩家的分类战绩数据（PVP/排位/其他模式分开）。若玩家隐藏了游戏档案，会明确提示。
        注意：本工具返回的是玩家整体战绩；若用户想了解某艘具体船只的战绩，请改用 wows_get_player_ship_stats。

        Args:
            account_id(string): 玩家的 account_id（纯数字字符串，从 wows_search_player 的返回结果中获取）
            region(string): 玩家所在区服（asia/eu/na，从 wows_search_player 结果获取。不传则用默认区服）
        """
        try:
            client = self._ensure_client()
        except RuntimeError as e:
            return f"[查询失败] {e}"
        r = region.strip() if region and region.strip() else self.config.get("region", "asia")
        try:
            info = await client.get_player_info(account_id, extra=DEFAULT_PLAYER_EXTRA, region=r)
        except WowsAPIError as e:
            return f"[查询失败] 获取玩家详情失败：{e}"
        if not info:
            return f"[查询失败] 未找到 account_id 为 {account_id} 的玩家（区服 {r}）。"
        return self._fmt_player_detail(info)

    @filter.llm_tool(name="wows_get_player_ship_stats")
    async def wows_get_player_ship_stats_tool(
        self, event: AstrMessageEvent, account_id: str, region: str = "", ship_id: str = ""
    ) -> str:
        """查询战舰世界（WoWs）玩家在某艘（或所有）船只上的战绩统计，按 PVP 单人/双人/三人、排位、其他模式分类展示。
        何时使用：当用户想了解某个玩家在特定船只上的表现（如"他用岛风打得怎么样"），或想浏览该玩家所有船只的战绩概览时调用。
        重要：account_id 是纯数字 ID，不是玩家昵称。若只有昵称，必须先调用 wows_search_player 获取 account_id 和 region。
        参数 ship_id 可选：传入具体 ship_id 时只返回该船战绩；不传或留空时返回玩家所有船只的战绩摘要（按场次降序，最多 20 艘）。

        Args:
            account_id(string): 玩家的 account_id（纯数字字符串，从 wows_search_player 的返回结果中获取）
            region(string): 玩家所在区服（asia/eu/na，从 wows_search_player 结果获取。不传则用默认区服）
            ship_id(string): 船只的 ship_id（数字字符串）。可选，留空则返回玩家所有船只的战绩摘要
        """
        try:
            client = self._ensure_client()
        except RuntimeError as e:
            return f"[查询失败] {e}"
        r = region.strip() if region and region.strip() else self.config.get("region", "asia")
        sid = ship_id.strip() if ship_id else None
        try:
            ships = await client.get_player_ship_stats(
                account_id, ship_id=sid, extra=DEFAULT_SHIP_EXTRA, region=r
            )
        except WowsAPIError as e:
            return f"[查询失败] 获取船只战绩失败：{e}"
        if not ships:
            if sid:
                return f"该玩家没有 ship_id={sid} 的战绩记录，或可能已隐藏游戏档案。"
            return "该玩家没有任何船只战绩记录，或可能已隐藏游戏档案。"
        return await self._fmt_player_ships(client, ships)

    @filter.llm_tool(name="wows_search_ship")
    async def wows_search_ship_tool(
        self, event: AstrMessageEvent, keyword: str
    ) -> str:
        """在战舰世界（WoWs）船只百科中按名称关键词搜索船只，返回匹配船只的等级、国籍、类型、ship_id 及核心参数（血量、射程、装填、航速、隐蔽等）。
        何时使用：当用户询问某艘船的信息（如"岛风是什么级别的"、"大和的射程多少"、"有没有叫 XX 的船"）时调用。也可用于从船名获取 ship_id，再配合 wows_get_player_ship_stats 查询玩家在该船上的战绩。
        返回内容：匹配船只的概要信息（文本格式）。若无匹配会明确告知。
        重要：返回的是白板数据（不含升级品和舰长技能加成），实际数值会受配置影响。回复用户时应说明这是基础数据。注意：本工具查询的是船只本身的百科数据，不是玩家战绩。

        Args:
            keyword(string): 船只名称关键词（英文名或部分名称，如 Shimakaze、Yamato、Montana）
        """
        try:
            client = self._ensure_client()
        except RuntimeError as e:
            return f"[查询失败] {e}"
        try:
            data = await client.get_ships_encyclopedia(limit=100, page_no=1)
        except WowsAPIError as e:
            return f"[查询失败] 查询船只失败：{e}"
        ships = data.get("data", {}) or {}
        kw = keyword.lower()
        matched = [
            s for s in ships.values()
            if kw in s.get("name", "").lower() or kw in str(s.get("ship_id", ""))
        ]
        if not matched:
            return f"未找到名称包含「{keyword}」的船只。可尝试更短的关键词。"
        matched.sort(key=lambda s: (s.get("tier", 0), s.get("name", "")))
        lines = [f"找到 {len(matched)} 艘匹配船只（最多展示 10 艘）："]
        for s in matched[:10]:
            lines.append(self._fmt_ship_brief(s))
        lines.append("（以上为白板数据，不含升级品和舰长技能加成，实际数值会受配置影响）")
        return "\n".join(lines)

    @filter.llm_tool(name="wows_search_clan")
    async def wows_search_clan_tool(
        self, event: AstrMessageEvent, name: str, region: str = ""
    ) -> str:
        """在战舰世界（WoWs）中按名称或标签搜索公会（Clan）。优先查指定区服（或默认区服），未找到时自动跨服查询其他区服。
        何时使用：当用户询问某个公会（如"XX 公会有多少人"、"带 [TAG] 标签的公会"）时调用。
        区服策略：可传入 region 指定区服（asia/eu/na）；不传则先查默认区服，未找到自动跨服。
        返回内容：匹配公会的详细信息（含标签、名称、成员数、指挥官等），标注所在区服。

        Args:
            name(string): 公会名称或标签（可含或不含方括号，如 "ABC" 或 "[ABC]"，至少 2 字符）
            region(string): 区服（asia/eu/na），可选。不传则先查默认区服，未找到再跨服
        """
        try:
            client = self._ensure_client()
        except RuntimeError as e:
            return f"[查询失败] {e}"
        default_region = self.config.get("region", "asia")
        target = region.strip() if region and region.strip() else default_region
        # 先查指定/默认区服
        try:
            clans = await client.search_clan(name, limit=10, region=target)
        except WowsAPIError as e:
            return f"[查询失败] 搜索公会失败：{e}"
        if clans:
            first = clans[0]
            try:
                info = await client.get_clan_info(first["clan_id"], extra="members", region=target)
            except WowsAPIError as e:
                return f"[查询失败] 获取公会详情失败：{e}"
            lines = [f"[{target}] " + self._fmt_clan_detail(info)]
            if len(clans) > 1:
                lines.append("")
                lines.append(f"其它候选公会（共 {len(clans) - 1} 个）：")
                for c in clans[1:6]:
                    lines.append(f"- [{c.get('tag', '')}] {c.get('name', '')} (clan_id={c.get('clan_id')})")
            return "\n".join(lines)
        # 默认区服没找到，跨服查其他区服
        if not (region and region.strip()):
            other = [r for r in ("asia", "eu", "na") if r != target]
            async def _search(r):
                try:
                    return r, await client.search_clan(name, limit=5, region=r)
                except WowsAPIError:
                    return r, []
            results = await asyncio.gather(*[_search(r) for r in other])
            all_clans = []
            for r, cs in results:
                for c in cs:
                    c["region"] = r
                    all_clans.append(c)
            if all_clans:
                first = all_clans[0]
                try:
                    info = await client.get_clan_info(first["clan_id"], extra="members", region=first["region"])
                except WowsAPIError as e:
                    return f"[查询失败] 获取公会详情失败：{e}"
                lines = [f"默认区服({target})未找到，跨服查到 {len(all_clans)} 个公会："]
                lines.append(f"[{first['region']}] " + self._fmt_clan_detail(info))
                if len(all_clans) > 1:
                    lines.append("")
                    lines.append(f"其它候选公会（共 {len(all_clans) - 1} 个）：")
                    for c in all_clans[1:6]:
                        lines.append(f"- [{c['region']}] [{c.get('tag', '')}] {c.get('name', '')}")
                return "\n".join(lines)
        return f"未找到名称或标签包含「{name}」的公会。"

    # ================================================================
    #  格式化辅助（供 LLM 工具使用，返回结构化文本）
    # ================================================================

    # 战绩模式分组：PVP / 排位 / 其他
    _PVP_MODES = [("单人", "pvp_solo"), ("双人", "pvp_div2"), ("三人", "pvp_div3")]
    _RANK_MODES = [("单人", "rank_solo"), ("双人", "rank_div2"), ("三人", "rank_div3")]
    _OTHER_MODES = [
        ("PVE", "pve"), ("行动-单人", "oper_solo"),
        ("行动-组队", "oper_div"), ("行动-困难", "oper_div_hard"),
        ("公会战", "clan"),
    ]

    @staticmethod
    def _fmt_mode_brief(m: dict) -> str:
        """简洁格式化单个模式的战绩。"""
        battles = m.get("battles", 0) or 0
        if not battles:
            return "无数据"
        wins = m.get("wins", 0) or 0
        wr = wins / battles * 100
        dmg = m.get("damage_dealt", 0) or 0
        avg_dmg = dmg / battles
        frags = m.get("frags", 0) or 0
        avg_frags = frags / battles
        return f"场次={battles}, 胜率={wr:.1f}%, 场均伤害={avg_dmg:.0f}, 场均击杀={avg_frags:.2f}"

    @staticmethod
    def _fmt_player_detail(info: dict) -> str:
        nick = info.get("nickname", "未知")
        aid = info.get("account_id", "?")
        hidden = info.get("hidden_profile", False)
        lines = [f"玩家: {nick} (account_id={aid})"]
        if hidden:
            lines.append("状态: 该玩家已隐藏游戏档案，无法查看战绩。")
            return "\n".join(lines)

        stats = info.get("statistics", {}) or {}
        total = stats.get("battles", 0)
        lines.append(f"总战斗场次: {total}")
        created = info.get("created_at", 0)
        if created:
            lines.append(f"账号创建: {datetime.datetime.fromtimestamp(created).strftime('%Y-%m-%d')}")
        last = info.get("last_battle_time", 0)
        if last:
            lines.append(f"最后战斗: {datetime.datetime.fromtimestamp(last).strftime('%Y-%m-%d')}")

        # PVP 战绩（单人/双人/三人分开）
        pvp_has = False
        for label, key in WwsQueryToolPlugin._PVP_MODES:
            m = stats.get(key, {}) or {}
            if m.get("battles", 0) > 0:
                if not pvp_has:
                    lines.append("")
                    lines.append("【PVP 战绩】")
                    pvp_has = True
                lines.append(f"  {label}: {WwsQueryToolPlugin._fmt_mode_brief(m)}")

        # 排位战绩（单人/双人/三人分开，与 PVP 分开）
        rank_has = False
        for label, key in WwsQueryToolPlugin._RANK_MODES:
            m = stats.get(key, {}) or {}
            if m.get("battles", 0) > 0:
                if not rank_has:
                    lines.append("")
                    lines.append("【排位战绩】")
                    rank_has = True
                lines.append(f"  {label}: {WwsQueryToolPlugin._fmt_mode_brief(m)}")

        # 其他模式（PVE/行动/公会战，集中展示）
        other_has = False
        for label, key in WwsQueryToolPlugin._OTHER_MODES:
            m = stats.get(key, {}) or {}
            if m.get("battles", 0) > 0:
                if not other_has:
                    lines.append("")
                    lines.append("【其他模式】")
                    other_has = True
                lines.append(f"  {label}: {WwsQueryToolPlugin._fmt_mode_brief(m)}")

        if not (pvp_has or rank_has or other_has):
            lines.append("暂无分类战绩数据。")
        return "\n".join(lines)

    @staticmethod
    async def _fmt_player_ships(client: "WowsAPIClient", ships: list) -> str:
        # 批量获取船名
        ship_ids = [s.get("ship_id") for s in ships if s.get("ship_id")]
        name_map = await client.get_ship_names(ship_ids) if ship_ids else {}
        # 按场次降序排列，最多展示 20 艘
        sorted_ships = sorted(ships, key=lambda s: s.get("battles", 0), reverse=True)
        lines = [f"共 {len(ships)} 艘船只的战绩记录（按场次降序，最多展示 20 艘）："]
        all_modes = WwsQueryToolPlugin._PVP_MODES + WwsQueryToolPlugin._RANK_MODES + WwsQueryToolPlugin._OTHER_MODES
        for s in sorted_ships[:20]:
            sid = s.get("ship_id", "?")
            info = name_map.get(str(sid), {})
            name = info.get("name", "未知")
            tier = info.get("tier", "?")
            lines.append(f"\n- [{tier}级] {name} (ship_id={sid})")
            # PVP（单人/双人/三人）
            for label, key in WwsQueryToolPlugin._PVP_MODES:
                m = s.get(key, {}) or {}
                if m.get("battles", 0) > 0:
                    wr = m.get("wins", 0) / m["battles"] * 100
                    lines.append(f"  PVP-{label}: {m['battles']}场, 胜率{wr:.1f}%, 场均伤害{m.get('damage_dealt', 0) / m['battles']:.0f}")
            # 排位
            for label, key in WwsQueryToolPlugin._RANK_MODES:
                m = s.get(key, {}) or {}
                if m.get("battles", 0) > 0:
                    wr = m.get("wins", 0) / m["battles"] * 100
                    lines.append(f"  排位-{label}: {m['battles']}场, 胜率{wr:.1f}%")
            # 其他模式（集中展示）
            other_parts = []
            for label, key in WwsQueryToolPlugin._OTHER_MODES:
                m = s.get(key, {}) or {}
                if m.get("battles", 0) > 0:
                    other_parts.append(f"{label}{m['battles']}场")
            if other_parts:
                lines.append(f"  其他: {', '.join(other_parts)}")
            # 无任何分类数据时显示总场次
            has_any = any(s.get(k, {}).get("battles", 0) > 0 for _, k in all_modes)
            if not has_any:
                lines.append(f"  总场次={s.get('battles', 0)}（无分类数据）")
        if len(sorted_ships) > 20:
            lines.append(f"\n…还有 {len(sorted_ships) - 20} 艘船未展示。")
        return "\n".join(lines)

    @staticmethod
    def _fmt_ship_brief(s: dict) -> str:
        name = s.get("name", "未知")
        tier = s.get("tier", "?")
        nation = s.get("nation", "?")
        stype = s.get("type", "?")
        sid = s.get("ship_id", "?")
        premium = "金币" if s.get("is_premium") else ("特种" if s.get("is_special") else "银币")
        dp = s.get("default_profile", {}) or {}
        armour = dp.get("armour", {}) or {}
        artillery = dp.get("artillery", {}) or {}
        mobility = dp.get("mobility", {}) or {}
        conceal = dp.get("concealment", {}) or {}
        return (
            f"- [{tier}级/{premium}] {name} (ship_id={sid})\n"
            f"  国籍: {nation}, 类型: {stype}\n"
            f"  血量: {armour.get('health', '-')}, "
            f"射程: {round(artillery.get('distance', 0), 1)}km, "
            f"装填: {round(artillery.get('shot_delay', 0), 1)}s\n"
            f"  航速: {round(mobility.get('max_speed', 0), 1)}节, "
            f"水面隐蔽: {round(conceal.get('detect_distance_by_ship', 0), 2)}km"
        )

    @staticmethod
    def _fmt_clan_detail(c: dict) -> str:
        name = c.get("name", "未知")
        tag = c.get("tag", "")
        cid = c.get("clan_id", "?")
        members_count = c.get("members_count", 0)
        leader = c.get("leader_name", "-")
        creator = c.get("creator_name", "-")
        lines = [f"公会: [{tag}] {name} (clan_id={cid})"]
        lines.append(f"成员数: {members_count}")
        lines.append(f"指挥官: {leader}")
        lines.append(f"创建者: {creator}")
        created = c.get("created_at", 0)
        if created:
            lines.append(f"创建时间: {datetime.datetime.fromtimestamp(created).strftime('%Y-%m-%d')}")
        desc = c.get("description", "")
        if desc:
            lines.append(f"简介: {desc}")
        members = c.get("members")
        if members:
            # WG API 返回 members 为 dict（键是 account_id，值是成员信息 dict）
            if isinstance(members, dict):
                member_list = list(members.values())
            elif isinstance(members, list):
                member_list = members
            else:
                member_list = []
            if member_list:
                lines.append(f"成员列表（共 {len(member_list)} 人，展示前 10）：")
                for m in member_list[:10]:
                    if isinstance(m, dict):
                        lines.append(f"  - {m.get('account_name', '?')} ({m.get('role', '')})")
        return "\n".join(lines)

    # ================================================================
    #  WEBUI 后端 API（供前端面板调用，与 LLM 工具独立共存）
    # ================================================================

    async def api_status(self):
        """检查配置与客户端状态。"""
        app_id = self.config.get("wg_app_id", "")
        return json_response({
            "configured": bool(app_id),
            "region": self.config.get("region", "asia"),
            "language": self.config.get("language", "zh-cn"),
            "client_ready": self.api_client is not None,
        })

    async def api_player_search(self):
        """搜索玩家。GET 参数: nickname, limit(可选)"""
        nickname = request.query.get("nickname", "")
        if not nickname:
            return error_response("nickname 不能为空")
        try:
            limit = int(request.query.get("limit", "20"))
        except (TypeError, ValueError):
            limit = 20
        try:
            client = self._ensure_client()
            players = await client.search_player(nickname, limit=limit)
            return json_response({"players": players})
        except (RuntimeError, WowsAPIError) as e:
            return error_response(str(e))

    async def api_player_info(self):
        """查询玩家详情。GET 参数: account_id, extra(可选)"""
        account_id = request.query.get("account_id", "")
        if not account_id:
            return error_response("account_id 不能为空")
        extra = request.query.get("extra", DEFAULT_PLAYER_EXTRA)
        try:
            client = self._ensure_client()
            info = await client.get_player_info(account_id, extra=extra)
            return json_response({"player": info})
        except (RuntimeError, WowsAPIError) as e:
            return error_response(str(e))

    async def api_player_achievements(self):
        """查询玩家成就。GET 参数: account_id"""
        account_id = request.query.get("account_id", "")
        if not account_id:
            return error_response("account_id 不能为空")
        try:
            client = self._ensure_client()
            data = await client.get_player_achievements(account_id)
            return json_response({"achievements": data})
        except (RuntimeError, WowsAPIError) as e:
            return error_response(str(e))

    async def api_player_ships(self):
        """查询玩家船只战绩。GET 参数: account_id, ship_id(可选), extra(可选)"""
        account_id = request.query.get("account_id", "")
        if not account_id:
            return error_response("account_id 不能为空")
        ship_id = request.query.get("ship_id") or None
        extra = request.query.get("extra", DEFAULT_SHIP_EXTRA)
        try:
            client = self._ensure_client()
            ships = await client.get_player_ship_stats(account_id, ship_id=ship_id, extra=extra)
            # 关联船名（批量查询百科）
            ship_ids = [s.get("ship_id") for s in ships if s.get("ship_id")]
            if ship_ids:
                name_map = await client.get_ship_names(ship_ids)
                for s in ships:
                    info = name_map.get(str(s.get("ship_id", "")), {})
                    s["ship_name"] = info.get("name", "")
                    s["ship_tier"] = info.get("tier", "")
                    s["ship_nation"] = info.get("nation", "")
                    s["ship_type"] = info.get("type", "")
            return json_response({"ships": ships})
        except (RuntimeError, WowsAPIError) as e:
            return error_response(str(e))

    async def api_encyclopedia_ships(self):
        """查询船只百科。GET 参数: nation(可选), type(可选), page_no(可选), limit(可选)"""
        nation = request.query.get("nation") or None
        ship_type = request.query.get("type") or None
        try:
            page_no = int(request.query.get("page_no", "1"))
        except (TypeError, ValueError):
            page_no = 1
        try:
            limit = int(request.query.get("limit", "100"))
        except (TypeError, ValueError):
            limit = 100
        try:
            client = self._ensure_client()
            data = await client.get_ships_encyclopedia(
                nation=nation, ship_type=ship_type, limit=limit, page_no=page_no
            )
            return json_response({
                "ships": data.get("data", {}),
                "meta": data.get("meta", {}),
            })
        except (RuntimeError, WowsAPIError) as e:
            return error_response(str(e))

    async def api_encyclopedia_info(self):
        """查询百科信息。"""
        try:
            client = self._ensure_client()
            data = await client.get_encyclopedia_info()
            return json_response({"info": data})
        except (RuntimeError, WowsAPIError) as e:
            return error_response(str(e))

    async def api_clan_search(self):
        """搜索公会。GET 参数: search, limit(可选)"""
        search = request.query.get("search", "")
        if not search:
            return error_response("search 不能为空")
        try:
            limit = int(request.query.get("limit", "20"))
        except (TypeError, ValueError):
            limit = 20
        try:
            client = self._ensure_client()
            clans = await client.search_clan(search, limit=limit)
            return json_response({"clans": clans})
        except (RuntimeError, WowsAPIError) as e:
            return error_response(str(e))

    async def api_clan_info(self):
        """查询公会详情。GET 参数: clan_id"""
        clan_id = request.query.get("clan_id", "")
        if not clan_id:
            return error_response("clan_id 不能为空")
        try:
            client = self._ensure_client()
            info = await client.get_clan_info(clan_id, extra="members")
            return json_response({"clan": info})
        except (RuntimeError, WowsAPIError) as e:
            return error_response(str(e))

    async def terminate(self):
        """插件销毁时清理资源。"""
        if self.api_client:
            await self.api_client.close()
            self.api_client = None
