"""WoWs 插件验证脚本（不依赖 AstrBot 框架）。

验证内容：
1. wows_api.py 模块能否正常导入（依赖 aiohttp）
2. main.py 中 LLM 工具的 docstring 格式是否符合 @filter.llm_tool 解析要求
3. WG API 真实调用测试（船只百科 / 玩家搜索 / 玩家详情 / 公会搜索）

用法（API Key 仅通过参数传入，不写入任何文件）：
  python verify.py --app-id YOUR_APP_ID
  python verify.py --app-id YOUR_APP_ID --region asia
  或使用环境变量：
  set WG_APP_ID=YOUR_APP_ID   (Windows CMD)
  $env:WG_APP_ID="YOUR_APP_ID"  (PowerShell)
  python verify.py
"""
import argparse
import asyncio
import os
import re
import sys

_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _PLUGIN_DIR)

# Windows 终端默认 GBK 编码，无法输出 ✓ 等字符，强制 UTF-8
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")


def step1_check_import():
    """检查 wows_api.py 能否导入。"""
    print("\n[1/3] 检查模块导入...")
    ok = True
    try:
        import aiohttp
        print(f"  ✓ aiohttp 已安装: {aiohttp.__version__}")
    except ImportError:
        print("  ✗ aiohttp 未安装，请运行: pip install aiohttp")
        ok = False
    try:
        from wows_api import WowsAPIClient, WowsAPIError, REGION_BASE_URL
        print("  ✓ wows_api 模块导入成功")
        print(f"  ✓ 支持区服: {list(REGION_BASE_URL.keys())}")
    except Exception as e:
        print(f"  ✗ wows_api 导入失败: {e}")
        ok = False
    return ok


def step2_check_docstrings():
    """检查 main.py 中 LLM 工具 docstring 格式。"""
    print("\n[2/3] 检查 LLM 工具 docstring 格式...")
    main_path = os.path.join(_PLUGIN_DIR, "main.py")
    with open(main_path, "r", encoding="utf-8") as f:
        source = f.read()

    # 匹配 @filter.llm_tool(name="xxx") 装饰的 async 函数及其 docstring
    pattern = (
        r'@filter\.llm_tool\(name="(\w+)"\)\s*\n'
        r'\s*async\s+def\s+(\w+)\s*\([^)]*\)[^:]*:\s*\n'
        r'\s*("""[\s\S]*?""")'
    )
    matches = re.findall(pattern, source)
    if not matches:
        print("  ✗ 未找到任何 @filter.llm_tool 工具")
        return False

    print(f"  找到 {len(matches)} 个 LLM 工具")
    all_ok = True
    valid_types = {"string", "number", "object", "boolean", "array", "array[string]", "array[number]"}

    for tool_name, func_name, raw_doc in matches:
        print(f"\n  ── 工具: {tool_name} (函数: {func_name}) ──")
        doc = raw_doc.strip('"').strip()
        # 第一行描述
        first_line = doc.split("\n")[0].strip()
        if not first_line:
            print(f"    ✗ 第一行缺少工具描述")
            all_ok = False
        else:
            print(f"    ✓ 描述: {first_line[:70]}{'...' if len(first_line) > 70 else ''}")
        # Args 段
        if "Args:" not in doc:
            print(f"    ✗ 缺少 Args: 段（LLM 将无法接收参数）")
            all_ok = False
            continue
        args_section = doc.split("Args:")[1]
        # 匹配 参数名(类型): 描述
        param_pattern = r'(\w+)\((\w+(?:\[\w+\])?)\):\s*(.+)'
        params = re.findall(param_pattern, args_section)
        if not params:
            print(f"    ✗ Args 段格式错误（应为: 参数名(类型): 描述）")
            all_ok = False
        else:
            for pname, ptype, pdesc in params:
                type_ok = ptype in valid_types
                mark = "✓" if type_ok else "✗"
                print(f"    {mark} 参数: {pname}({ptype}) — {pdesc.strip()[:50]}")
                if not type_ok:
                    all_ok = False
    return all_ok


async def step3_test_wg_api(app_id, region):
    """实际调用 WG API 测试。"""
    print(f"\n[3/3] WG API 真实调用测试 (region={region})...")
    from wows_api import WowsAPIClient, WowsAPIError
    client = WowsAPIClient(application_id=app_id, region=region, language="zh-cn")
    results = []

    # 测试 A: 船只百科
    print("\n  A. 查询船只百科（日本驱逐舰，前 5 艘）...")
    try:
        data = await client.get_ships_encyclopedia(
            nation="japan", ship_type="Destroyer", limit=5, page_no=1
        )
        ships = data.get("data", {}) or {}
        meta = data.get("meta", {}) or {}
        print(f"    ✓ 成功: 共 {meta.get('total', '?')} 艘，本页返回 {len(ships)} 艘")
        for s in list(ships.values())[:3]:
            print(f"      - [{s.get('tier')}级] {s.get('name')} ({s.get('nation')}/{s.get('type')})")
        results.append(True)
    except WowsAPIError as e:
        print(f"    ✗ 失败: {e}")
        results.append(False)

    # 测试 B: 搜索玩家
    print("\n  B. 搜索玩家 'test' ...")
    test_aid = None
    try:
        players = await client.search_player("test", limit=3, search_type="startswith")
        print(f"    ✓ 成功: 找到 {len(players)} 个玩家")
        for p in players[:3]:
            print(f"      - {p.get('nickname')} (account_id={p.get('account_id')})")
        if players:
            test_aid = players[0]["account_id"]
        results.append(True)
    except WowsAPIError as e:
        print(f"    ✗ 失败: {e}")
        results.append(False)

    # 测试 C: 玩家详情（用搜索到的 account_id）
    if test_aid:
        print(f"\n  C. 查询玩家详情 (account_id={test_aid}) ...")
        try:
            info = await client.get_player_info(
                test_aid, extra="statistics.pvp_solo,statistics.rank_solo"
            )
            nick = info.get("nickname", "?")
            hidden = info.get("hidden_profile", False)
            stats = info.get("statistics", {}) or {}
            battles = stats.get("battles", 0)
            pvp = stats.get("pvp_solo", {}) or {}
            print(f"    ✓ 成功: {nick}, 总场次={battles}, 隐藏档案={hidden}")
            if pvp and pvp.get("battles", 0) > 0:
                pb = pvp["battles"]
                pw = pvp.get("wins", 0)
                wr = pw / pb * 100 if pb else 0
                print(f"      PVP 单人: {pb}场, 胜率={wr:.1f}%, 场均伤害={pvp.get('damage_dealt', 0) / pb:.0f}")
            results.append(True)
        except WowsAPIError as e:
            print(f"    ✗ 失败: {e}")
            results.append(False)

    # 测试 D: 搜索公会（WG API 要求至少 2 字符）
    print("\n  D. 搜索公会 'AB' ...")
    try:
        clans = await client.search_clan("AB", limit=3)
        print(f"    ✓ 成功: 找到 {len(clans)} 个公会")
        for c in clans[:3]:
            print(f"      - [{c.get('tag')}] {c.get('name')} (clan_id={c.get('clan_id')})")
        results.append(True)
    except WowsAPIError as e:
        print(f"    ✗ 失败: {e}")
        results.append(False)

    await client.close()
    passed = sum(results)
    total = len(results)
    print(f"\n  WG API 测试: {passed}/{total} 通过")
    return passed == total


def main():
    parser = argparse.ArgumentParser(description="WoWs 插件验证脚本")
    parser.add_argument("--app-id", default=os.environ.get("WG_APP_ID", ""),
                        help="WG Application ID（也可用环境变量 WG_APP_ID）")
    parser.add_argument("--region", default="asia", choices=["asia", "eu", "na"],
                        help="区服，默认 asia（俄服已不归WG管理）")
    args = parser.parse_args()

    print("=" * 64)
    print("  WoWs 插件验证脚本")
    print("=" * 64)

    r1 = step1_check_import()
    r2 = step2_check_docstrings()
    r3 = False
    if args.app_id:
        if r1:
            r3 = asyncio.run(step3_test_wg_api(args.app_id, args.region))
        else:
            print("\n[3/3] 跳过 WG API 测试（模块导入失败）")
    else:
        print("\n[3/3] 跳过 WG API 测试（未提供 API Key）")
        print("    用法: python verify.py --app-id YOUR_APP_ID")
        print("    或:   设置环境变量 WG_APP_ID 后运行 python verify.py")

    print("\n" + "=" * 64)
    print("  验证总结")
    print("=" * 64)
    print(f"  [1] 模块导入:        {'✓ 通过' if r1 else '✗ 失败'}")
    print(f"  [2] docstring 格式:  {'✓ 通过' if r2 else '✗ 有问题'}")
    print(f"  [3] WG API 调用:     {'✓ 通过' if r3 else '✗ 未测/失败'}")
    ok = r1 and r2 and r3
    print(f"\n  总体: {'✓ 全部通过' if ok else '✗ 存在问题，请检查上方详情'}")
    print("=" * 64)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
