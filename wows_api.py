"""Wargaming World of Warships API 客户端封装。

提供对 WoWs 官方 API 的异步访问，涵盖玩家、船只、公会等数据查询。
所有方法均为协程，基于 aiohttp 实现。
"""
from __future__ import annotations

import time
from typing import Any, Optional, Union

import aiohttp

# 区服到 API 根地址的映射
# 注意：WoWs 俄服已不归 Wargaming 管理（转由 Lesta Games 运营），WG API 不支持 RU 区。
REGION_BASE_URL = {
    "asia": "https://api.worldofwarships.asia",
    "eu": "https://api.worldofwarships.eu",
    "na": "https://api.worldofwarships.com",
}

# 玩家战绩分模式默认 extra 字段
# PVP: pvp_solo/pvp_div2/pvp_div3
# 排位: rank_solo/rank_div2/rank_div3
# 其他: pve/oper_solo/oper_div/oper_div_hard/clan
DEFAULT_PLAYER_EXTRA = (
    "statistics.pvp_solo,statistics.pvp_div2,statistics.pvp_div3,"
    "statistics.rank_solo,statistics.rank_div2,statistics.rank_div3,"
    "statistics.pve,statistics.oper_solo,statistics.oper_div,statistics.oper_div_hard,"
    "statistics.clan"
)
DEFAULT_SHIP_EXTRA = (
    "pvp_solo,pvp_div2,pvp_div3,"
    "rank_solo,rank_div2,rank_div3,"
    "pve,oper_solo,oper_div,oper_div_hard,"
    "clan"
)

AccountId = Union[int, str, list]


class WowsAPIError(Exception):
    """WG API 调用异常。"""

    def __init__(self, code: int, message: str, field: str = ""):
        self.code = code
        self.message = message
        self.field = field
        super().__init__(f"[{code}] {message}" + (f" (field: {field})" if field else ""))


class WowsAPIClient:
    """Wargaming World of Warships API 异步客户端。

    Args:
        application_id: WG Application ID（必填，申请见 https://developers.wargaming.net/）
        region: 区服，asia / eu / na（不支持 ru）
        language: 返回数据语言，默认 zh-cn
        timeout: 请求超时秒数
    """

    def __init__(
        self,
        application_id: str,
        region: str = "asia",
        language: str = "zh-cn",
        timeout: int = 10,
    ):
        if not application_id:
            raise ValueError("application_id 不能为空，请先在插件配置中填写 WG API Application ID")
        self.application_id = application_id
        self.region = region if region in REGION_BASE_URL else "asia"
        self.base_url = REGION_BASE_URL[self.region]
        self.language = language
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: Optional[aiohttp.ClientSession] = None
        # 简易内存缓存（百科数据）
        self._cache: dict[str, tuple[float, Any]] = {}
        self.cache_ttl = 0

    def set_cache_ttl(self, ttl: int) -> None:
        self.cache_ttl = max(0, int(ttl))

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self.timeout)
        return self._session

    async def _request(
        self,
        method_block: str,
        method_name: str,
        *,
        region: Optional[str] = None,
        cache_key: Optional[str] = None,
        **params: Any,
    ) -> Any:
        """统一请求方法。

        Args:
            method_block: 方法块名，如 account / encyclopedia / ships / clans
            method_name: 方法名，如 list / info / stats
            region: 指定区服（asia/eu/na），为 None 时用客户端默认区服
            cache_key: 若提供且 cache_ttl>0，则启用缓存
            **params: 查询参数
        """
        if cache_key and self.cache_ttl > 0:
            hit = self._cache.get(cache_key)
            if hit and time.time() - hit[0] < self.cache_ttl:
                return hit[1]

        base = REGION_BASE_URL.get(region, self.base_url) if region else self.base_url
        url = f"{base}/wows/{method_block}/{method_name}/"
        params.setdefault("application_id", self.application_id)
        params.setdefault("language", self.language)

        # 将列表/元组参数转为逗号分隔字符串，bool 转为 0/1
        cleaned: dict[str, str] = {}
        for k, v in params.items():
            if v is None:
                continue
            if isinstance(v, (list, tuple)):
                cleaned[k] = ",".join(str(x) for x in v)
            elif isinstance(v, bool):
                cleaned[k] = "1" if v else "0"
            else:
                cleaned[k] = str(v)

        session = await self._get_session()
        try:
            async with session.get(url, params=cleaned) as resp:
                data = await resp.json(content_type=None)
        except aiohttp.ClientError as e:
            raise WowsAPIError(-1, f"网络请求失败: {e}") from e
        except Exception as e:
            raise WowsAPIError(-1, f"解析响应失败: {e}") from e

        if data.get("status") != "ok":
            err = data.get("error", {}) or {}
            raise WowsAPIError(
                code=err.get("code", -1),
                message=err.get("message", "未知错误"),
                field=err.get("field", ""),
            )

        if cache_key and self.cache_ttl > 0:
            self._cache[cache_key] = (time.time(), data)
        return data

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    # ==================== 账号相关 ====================

    async def search_player(
        self,
        nickname: str,
        limit: int = 10,
        search_type: str = "startswith",
        region: Optional[str] = None,
    ) -> list[dict]:
        """搜索玩家列表。

        Args:
            nickname: 玩家昵称（startswith 模式至少 3 字符，exact 可逗号分隔多个）
            limit: 返回条数，上限 100
            search_type: startswith / exact
            region: 指定区服，None 用默认
        """
        data = await self._request(
            "account", "list",
            region=region,
            search=nickname,
            type=search_type,
            limit=min(limit, 100),
        )
        return data.get("data", []) or []

    async def get_player_info(
        self,
        account_id: AccountId,
        extra: str = DEFAULT_PLAYER_EXTRA,
        region: Optional[str] = None,
    ) -> dict:
        """获取玩家详情及战绩。

        Args:
            account_id: 玩家 ID，支持单个或列表（最多 100）
            extra: 额外字段，用于开启分模式战绩
            region: 指定区服，None 用默认
        """
        data = await self._request(
            "account", "info",
            region=region,
            account_id=account_id,
            extra=extra or None,
        )
        result = data.get("data", {}) or {}
        if isinstance(account_id, (list, tuple)):
            return result
        return result.get(str(account_id), {})

    async def get_player_achievements(self, account_id: AccountId, region: Optional[str] = None) -> dict:
        """获取玩家成就。"""
        data = await self._request("account", "achievements", region=region, account_id=account_id)
        result = data.get("data", {}) or {}
        if isinstance(account_id, (list, tuple)):
            return result
        return result.get(str(account_id), {})

    async def get_player_stats_by_date(
        self,
        account_id: AccountId,
        dates: str,
        extra: str = DEFAULT_PLAYER_EXTRA,
    ) -> dict:
        """按日期获取玩家统计。

        Args:
            dates: 日期，格式 YYYYMMDD，逗号分隔多个或范围
        """
        data = await self._request(
            "account", "statsbydate",
            account_id=account_id,
            dates=dates,
            extra=extra or None,
        )
        result = data.get("data", {}) or {}
        if isinstance(account_id, (list, tuple)):
            return result
        return result.get(str(account_id), {})

    # ==================== 船只相关 ====================

    async def get_player_ship_stats(
        self,
        account_id: AccountId,
        ship_id: Union[int, str, list, None] = None,
        extra: str = DEFAULT_SHIP_EXTRA,
        region: Optional[str] = None,
    ) -> list[dict]:
        """获取玩家每艘船的战绩统计。

        Args:
            account_id: 玩家 ID
            ship_id: 指定船只 ID（可选，支持列表最多 100）
            extra: 额外字段，开启分模式战绩
            region: 指定区服，None 用默认
        """
        params: dict[str, Any] = {"account_id": account_id}
        if ship_id is not None:
            params["ship_id"] = ship_id
        if extra:
            params["extra"] = extra
        data = await self._request("ships", "stats", region=region, **params)
        result = data.get("data", {}) or {}
        return result.get(str(account_id), []) or []

    async def get_ships_encyclopedia(
        self,
        nation: Optional[str] = None,
        ship_type: Optional[str] = None,
        ship_id: Union[int, str, list, None] = None,
        limit: int = 100,
        page_no: int = 1,
        fields: Optional[str] = None,
        use_cache: bool = True,
    ) -> dict:
        """获取船只百科。

        Args:
            nation: 国家，如 japan / usa / germany
            ship_type: 船只类型，如 Destroyer / Battleship / Cruiser / AirCarrier / Submarine
            ship_id: 指定船只 ID
            limit: 每页条数，上限 100
            page_no: 页码
            fields: 字段过滤
            use_cache: 是否启用缓存
        """
        params: dict[str, Any] = {
            "limit": min(limit, 100),
            "page_no": max(page_no, 1),
        }
        if nation:
            params["nation"] = nation
        if ship_type:
            params["type"] = ship_type
        if ship_id is not None:
            params["ship_id"] = ship_id
        if fields:
            params["fields"] = fields

        cache_key = None
        if use_cache and not ship_id:
            cache_key = f"encyclopedia:ships:{nation}:{ship_type}:{limit}:{page_no}:{fields}"
        data = await self._request("encyclopedia", "ships", cache_key=cache_key, **params)
        return data

    async def get_ship_names(self, ship_ids: list) -> dict[str, dict]:
        """批量获取 ship_id 到船只概要信息的映射。

        利用百科 API 的 ship_id 参数批量查询（每批最多 100 个），
        用于将玩家船只战绩中的 ship_id 关联到船名。

        Args:
            ship_ids: ship_id 列表

        Returns:
            {ship_id_str: {"name", "tier", "nation", "type", "is_premium", ...}}
        """
        result: dict[str, dict] = {}
        if not ship_ids:
            return result
        batch_size = 100
        for i in range(0, len(ship_ids), batch_size):
            batch = ship_ids[i:i + batch_size]
            data = await self._request("encyclopedia", "ships", ship_id=batch)
            result.update(data.get("data", {}) or {})
        return result

    async def get_encyclopedia_info(self, use_cache: bool = True) -> dict:
        """获取百科总体信息（国家、船只类型、模块、消耗品等字典）。"""
        cache_key = "encyclopedia:info" if use_cache else None
        data = await self._request("encyclopedia", "info", cache_key=cache_key)
        return data.get("data", {}) or {}

    # ==================== 公会相关 ====================

    async def search_clan(self, search: str, limit: int = 10, region: Optional[str] = None) -> list[dict]:
        """搜索公会。

        Args:
            search: 公会名称或标签的一部分（至少 2 字符）
            limit: 返回条数，上限 100
            region: 指定区服，None 用默认
        """
        data = await self._request(
            "clans", "list",
            region=region,
            search=search,
            limit=min(limit, 100),
        )
        return data.get("data", []) or []

    async def get_clan_info(
        self,
        clan_id: AccountId,
        extra: str = "members",
        region: Optional[str] = None,
    ) -> dict:
        """获取公会详情。

        Args:
            clan_id: 公会 ID（支持列表最多 100）
            extra: 额外字段，members 返回成员详情
            region: 指定区服，None 用默认
        """
        data = await self._request(
            "clans", "info",
            region=region,
            clan_id=clan_id,
            extra=extra or None,
        )
        result = data.get("data", {}) or {}
        if isinstance(clan_id, (list, tuple)):
            return result
        return result.get(str(clan_id), {})

    async def get_clan_account_info(self, account_id: AccountId) -> dict:
        """获取玩家所在公会数据。"""
        data = await self._request("clans", "accountinfo", account_id=account_id)
        result = data.get("data", {}) or {}
        if isinstance(account_id, (list, tuple)):
            return result
        return result.get(str(account_id), {})

    async def get_clan_glossary(self) -> dict:
        """获取公会术语表。"""
        data = await self._request("clans", "glossary", cache_key="clans:glossary")
        return data.get("data", {}) or {}
