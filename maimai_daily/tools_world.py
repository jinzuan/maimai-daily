"""生活圈工具 mixin（从 plugin.py 抽出）：场景/物件/盆栽的查看、交互与编辑。"""
from __future__ import annotations

import asyncio
from datetime import datetime
import json
import time
from typing import Any
from maibot_sdk import Tool

from maimai_daily.world import WorldStore
from maimai_daily.world_craft import craft_action
from maimai_daily.world_condition import condition_action
from maimai_daily.world_text import WORLD_ACTION_ERROR
from maimai_daily.world_entry import world_enter
from maimai_daily import world_lookup
from maimai_daily.weather import get_weather
from maimai_daily.world_guide import world_guide_text
from maimai_daily.world_utils import finite_price
from maimai_daily.world_pricing import catalog_quote, record_price_trade

AVATAR_ACTIONS = frozenset({
    "wear", "remove", "shower", "avatar", "hold", "release", "pocket_put",
    "pocket_take", "equip_bag", "bag_put", "bag_take", "bag_remove",
    "outfit_save", "outfit_wear", "outfit_list", "outfit_delete",
    "accessory_wear", "accessory_remove",
    "wash_clothes",
})
EFFECT_ACTIONS = frozenset({
    "set_action", "use", "catalog_register", "catalog_search", "catalog_browse",
    "catalog_interact", "catalog_gc", "catalog_list",
    "buy", "sell", "gift", "discard", "ledger",
    "order_place", "order_list", "order_cancel", "order_pick",
    "shop_browse", "shop_search", "shop_checkout", "app_scroll", "app_search",
    "pack_apply",
    "collect_snow", "make_snowman", "use_dryer",
    "rent", "market_list", "market_browse", "market_buy",
    "guide", "place_item", "craft_define", "craft_step",
    "rules_get", "rules_set",
    "weather_define", "weather_set", "weather_forecast",
    "rental_list", "rental_return",
    "service_list", "service_use",
    "health_define", "health_observe", "health_summary", "health_series",
    "health_effect_define", "health_effect_list", "health_effect_delete", "health_apply",
    "health_cycle_log", "health_cycle_summary", "health_cycle_delete",
    "person_define", "person_list", "person_delete", "person_interact", "person_encounter",
    "stock_define", "stock_list", "stock_quote", "stock_buy", "stock_sell", "stock_history",
    "order_change_location",
})

class WorldToolsMixin:
    @Tool(
        "life_world",
        brief_description="生活圈：按人设生成/编辑场景，进去看物件、浇水、挪盆栽、收拾",
        detailed_description=(
            "默认关（world.enabled=false）。空列表时可按人设自己用 set_scene 建场景。"
            "list 看场景；enter 进场景；look 展开物件（含耐久/磨损）；clean 收拾（计时）；water 浇水；move 挪盆栽；"
            "repair 用当前场景的 repair/workbench 工具修 object_id 的物件（payload 可 tool_id）；"
            "wash 手洗碗锅/clean/wash_clothes/use_dryer 都计时；chore_list 查作业；appliance_start 启动设备（attrs.auto_chore）；"
            "chore_collect 收尾（outcome=hang/basket）或不管；chore_ack 标记；wardrobe_put/take；hang_clothes；discard_ware 扔脏具；"
            "pose 在物件上摆姿势（如躺在床上）；weather 查当前天气（weather_enabled=true 才联网）；"
            "snapshot 只读看当前位置/pose/温度给后台；"
            "set_action 声明消耗/产出动作，use 在容器上用；window_open/window_close 用 object_id 开关可开的窗（别用 use）；"
            "wear/remove（payload 给 slot/layer）穿脱、shower 洗澡、avatar 看穿着与身体；"
            "hold/release/pocket_put/pocket_take 用双手和口袋（payload 可给 hand）；"
            "equip_bag/bag_put/bag_take/bag_remove 用背包（payload 可给 mode/hand）；"
            "outfit_save/outfit_wear/outfit_list/outfit_delete 用套装（payload 给 name）；"
            "accessory_wear/accessory_remove 戴/摘配饰（payload 给 slot）；"
            "wash_clothes 洗衣服；"
            "catalog_register/search/browse/interact/gc/list 管理发现物品类型与惰性 GC；"
            "buy/sell/gift/discard/ledger 用生活线钱交易并记来源账本；"
            "place_item 把已买到的 loose 物品摆进当前场景（≤40件、体积不超 capacity_l）。"
            "器材可用 catalog_register 带 attrs(tool_types/efficiency/quality/volume_l) → buy → "
            "place_item 摆进场景；snapshot 看 tools/volume；"
            "order_place/order_list/order_cancel/order_pick 网购下单/懒到货/取件；"
            "shop_browse/shop_search/shop_checkout 线下店；app_scroll/app_search 逛/搜 catalog；"
            "pack_apply 加载声明式 WorldPack（需 auto_expand=true）；"
            "collect_snow/make_snowman 雪；use_dryer 烘干（计时）；"
            "rent 租借；market_list/browse/buy 二手挂单/比价/成交；"
            "order_change_location 未到货前改地址；"
            "guide 看世界构建指南；craft_define/craft_step 声明制作配方/制作（工作台等设施）；"
            "rules_get/rules_set 看/改世界规则（有硬上下限）；"
            "weather_define/weather_set/weather_forecast 定义/设置/预报虚拟天气；"
            "rental_list/rental_return 看租借到期/归还；"
            "service_list/service_use 看/使用当前 venue 的声明式服务；"
            "health_define/observe/summary/series/effect_* 通用健康指标（非诊断）；"
            "person_* NPC 网上/现实分层；person_encounter 记录一起做过什么；"
            "person_define 可带 gender/occupation/age_band/call_name（默认按职业+性别自动叫叔叔阿姨等）；"
            "stock_* 是纸面虚拟股市（stock_define/list/quote/buy/sell/history；非真实券商、不是投资建议）；"
            "set_scene / set_plant 接收 payload（JSON 字符串）增改，delete_scene / delete_plant 删除。"
            "set_scene 可带 tier=city/large/small/room、floor/floor_label；"
            "floor_index 看楼层索引；list 传 scene_id 看下一层。"
            "set_scene payload: {\"id\":\"study\",\"name\":\"书房\",\"hint\":\"...\",\"objects\":"
            "[{\"id\":\"desk\",\"name\":\"书桌\",\"hint\":\"...\",\"detail\":\"...\"}]}；"
            "set_plant payload: {\"id\":\"pothos\",\"name\":\"绿萝\",\"species\":\"绿萝\",\"location\":\"study\","
            "\"grow_days\":45,\"water_per_day\":0.04,\"min_water\":0.25,\"stage\":0.2,\"water\":0.7,"
            "\"yield_food_id\":\"herb\",\"yield_amount\":1}；harvest 用 object_id 收获成熟产物。"
            "城市尺度：≤1城、≤5大区、每大区≤30小场景（校园≤50）、每小场景≤20房间；"
            "每场景≤40物件、8盆栽；纯代码懒规则，不调模型。"),
        parameters={
            "action": {"type": "string", "description":
                       "list/enter/look/clean/water/harvest/move/pose/snapshot/weather/repair/wash/discard_ware/"
                                                      "set_action/use/wear/remove/shower/avatar/"
                                                      "hold/release/pocket_put/pocket_take/"
                                                      "equip_bag/bag_put/bag_take/bag_remove/"
                                                      "outfit_save/outfit_wear/outfit_list/outfit_delete/"
                                                      "accessory_wear/accessory_remove/"
                                                      "wash_clothes/"
                                                      "catalog_register/catalog_search/catalog_browse/"
                                                      "catalog_interact/catalog_gc/catalog_list/"
                                                      "buy/sell/gift/discard/ledger/"
                                                      "order_place/order_list/order_cancel/order_pick/"
                                                      "shop_browse/shop_search/shop_checkout/app_scroll/app_search/"
                                                      "pack_apply/"
                                                      "collect_snow/make_snowman/use_dryer/"
                                                      "chore_list/appliance_start/chore_collect/chore_ack/"
                                                      "wardrobe_put/wardrobe_take/hang_clothes/"
                                                      "rent/market_list/market_browse/market_buy/"
                                                      "order_change_location/"
                       "guide/"
                       "rules_get/rules_set/"
                       "place_item/weather_define/weather_set/weather_forecast/"
                       "rental_list/rental_return/sensor_read/"
                       "floor_index/"
                       "window_open/window_close/"
                       "set_scene/delete_scene/set_plant/delete_plant"},
            "scene_id": {"type": "string", "description": "enter/clean 的场景 id、move 的目标场景或 delete_scene 的 id"},
            "object_id": {"type": "string", "description": "look/water/move 的物件或盆栽 id，或 delete_plant 的 id"},
            "pose": {"type": "string", "description": "pose 动作的姿势，如 躺着/坐着"},
            "payload": {"type": "string", "description": "set_scene / set_plant 的 JSON 对象"},
        },
    )
    async def tool_life_world(self, action: str = "list", scene_id: str = "",
                              object_id: str = "", payload: str = "", pose: str = "",
                              **kwargs: Any) -> dict[str, Any]:
        del kwargs
        if not self.config.world.enabled:
            return {"success": False, "description": "disabled", "error": "生活圈已关（world.enabled=false）。"}
        svc, err = self._service_or_error()
        if err:
            return err
        now = time.time()
        now_dt = datetime.now(self._timezone())
        hour = now_dt.hour
        store = WorldStore(self._data_dir() / "world_state.json", now)
        a = (action or "list").strip().lower()
        if a == "guide":
            return {"success": True, "description": "ok", "content": await world_guide_text(
                getattr(self, "ctx", None), self.config.plugin.display_name)}
        try:
            handled = condition_action(store, a, payload, object_id, now, self.config.world)
            if handled is not None:
                return handled
            if a in ("list", "scenes"):
                return world_lookup.hierarchy_list(store, scene_id.strip())
            if a == "floor_index":
                return world_lookup.hierarchy_floor_index(store, scene_id.strip())
            if a == "snapshot":
                return self._world_snapshot(store, now_dt, now, hour, svc.engine.state)
            if a == "weather":
                return await self._world_weather(store, now)
            if a in EFFECT_ACTIONS:
                return self._world_effect(store, svc, a, payload, object_id, now)
            if a in AVATAR_ACTIONS:
                return self._world_avatar(store, svc, a, payload, object_id)
            if a in ("set_scene", "set_plant"):
                data = json.loads(payload or "{}")
                if a == "set_scene":
                    info = store.set_scene(data, now, allow_new=bool(self.config.world.auto_expand))
                    store.save()
                    content = f"已保存场景：{info['name']}（{info['id']}），{len(info['objects'])} 个物件。"
                else:
                    info = store.set_plant(data, now, allow_new=bool(self.config.world.auto_expand))
                    store.save()
                    scene_name = store.data["scenes"].get(info["location"], {}).get("name", info["location"])
                    content = (f"已保存盆栽：{info['name']}（{info['species']}）在{scene_name}，"
                               f"生长周期 {info['grow_days']:g} 天。")
                return {"success": True, "description": "ok", "content": content, **info}
            if a == "delete_scene":
                store.delete_scene(scene_id.strip())
                store.save()
                return {"success": True, "description": "ok", "content": "场景已删除。"}
            if a == "delete_plant":
                store.delete_plant(object_id.strip())
                store.save()
                return {"success": True, "description": "ok", "content": "盆栽已删除。"}
            if a == "enter":
                return world_enter(self, store, svc, scene_id, payload, now_dt, now, hour)
            if a == "look":
                info = store.look(object_id.strip(), now)
                svc.add_day_note(f"在{info['scene']}看了看{info['name']}。", "world_look")
                sensory = store.current_sensory(now, hour, svc.engine.state)
                own = [x for x in sensory.get("items", [])
                       if x.get("object_id") == object_id.strip()]
                content = f"{info['name']}：{info['detail']}；成色：{info.get('durability_text', '')}"
                if own:
                    content += "；近处感觉：" + "；".join(x.get("text", "") for x in own[:3])
                return {"success": True, "description": "ok", "content": content,
                        "senses": own, **info}
            if a == "pose":
                info = store.set_pose(object_id.strip(), pose, now)
                store.save()
                if info.get("pose"):
                    svc.add_day_note(f"在{info['path'][-1]}的{object_id.strip()}上{info['pose']}。", "world_pose")
                    content = f"你现在在「{ ' > '.join(info['path']) }」，{object_id.strip()} 上{info['pose']}。"
                    return {"success": True, "description": "ok", "content": content, **info}
                return {"success": True, "description": "ok", "content": "姿势已清空。", **info}
            if a == "harvest":
                from maimai_daily.world_object import harvest_result
                return harvest_result(store, svc, object_id.strip(), now)
            if a == "water":
                info = store.water_plant(object_id.strip(), now)
                store.save()
                svc.add_day_note(f"给{info['name']}浇了水。", "world_water")
                return {"success": True, "description": "ok",
                        "content": f"给{info['name']}浇了水：{info['state']}，水分100%。", **info}
            if a == "move":
                info = store.move_plant(object_id.strip(), scene_id.strip(), now)
                store.save()
                svc.add_day_note(f"把{info['name']}挪到了{info['scene']}。", "world_move")
                return {"success": True, "description": "ok",
                        "content": f"把{info['name']}挪到了{info['scene']}。", **info}
        except json.JSONDecodeError:
            return {"success": False, "description": "bad_json", "error": "payload 不是合法 JSON。"}
        except ValueError as exc:
            return {"success": False, "description": "bad_request", "error": str(exc)}
        except KeyError:
            return {"success": False, "description": "not_found", "error": "没这个场景、物件或盆栽。"}
        except LookupError:
            return {"success": False, "description": "bad_object", "error": "当前场景没有这个物件，或还没进场景。"}
        return {"success": False, "description": "bad_action", "error": WORLD_ACTION_ERROR}

    def _world_snapshot(self, store: WorldStore, now_dt: Any, now: float,
                        hour: int, state: Any = None) -> dict[str, Any]:
        info = store.snapshot(now, now_dt.month, hour, state, include_environment=False)
        if not info["location_id"]:
            content = "还没进入任何地点。"
        else:
            place = " > ".join(info["path"] or [info["name"]])
            where = f"，在{info['object_id']}上{info['pose']}" if info.get("pose") else ""
            content = f"{place}{where}；{info.get('environment_feel') or ''}；清洁度 {info.get('cleanliness')}"
            sensory = info.get("sensory") or {}
            if sensory.get("items"):
                content += "；此刻的感官：" + "；".join(
                    x.get("text", "") for x in sensory["items"][:3])
        return {"success": True, "description": "ok", "content": content, **info}

    def _world_avatar(self, store: WorldStore, svc: Any, a: str,
                      payload: str, object_id: str) -> dict[str, Any]:
        if a in ("avatar", "shower", "wash_clothes"):
            return self._avatar_basic(store, svc, a)
        data = json.loads(payload or "{}")
        if a in ("accessory_wear", "accessory_remove") or a.startswith("outfit_"):
            return self._avatar_accessories(store, svc, a, data, object_id)
        if a in ("equip_bag", "bag_put", "bag_take", "bag_remove",
                 "hold", "release", "pocket_put", "pocket_take"):
            return self._avatar_carry(store, svc, a, data, object_id)
        return self._avatar_wear(store, svc, a, data, object_id)

    def _avatar_basic(self, store: WorldStore, svc: Any, a: str) -> dict[str, Any]:
        if a == "avatar":
            info = store.avatar_status()
            worn = "、".join(w["name"] for w in info["worn"]) or "没穿"
            content = f"穿着：{worn}；卫生 {info['hygiene']}，体温 {info['body_temp_c']}，舒适 {info['comfort']}。"
            return {"success": True, "description": "ok", "content": content, "avatar": info}
        if a == "shower":
            info = store.shower()
            store.save()
            svc.add_day_note("洗了个澡。", "world_shower")
            return {"success": True, "description": "ok",
                    "content": f"洗好了，卫生 {info['hygiene']}，舒适 {info['comfort']}。", **info}
        info = store.wash_worn()
        store.save()
        svc.add_day_note("洗了衣服。", "world_wash")
        return {"success": True, "description": "ok", "content": f"洗好了 {info['count']} 件衣服。", **info}

    def _avatar_accessories(self, store: WorldStore, svc: Any, a: str,
                            data: dict[str, Any], object_id: str) -> dict[str, Any]:
        if a in ("accessory_wear", "accessory_remove"):
            slot = str(data.get("slot") or "")
            if a == "accessory_wear":
                info = store.wear_accessory(object_id.strip(), slot)
                text = f"戴上了{info['name']}（{slot}）。"
            else:
                info = store.remove_accessory(slot)
                text = f"摘下了{info['name']}。"
            store.save()
            svc.add_day_note(text, "world_accessory")
            return {"success": True, "description": "ok", "content": text, **info}
        name = str(data.get("name") or object_id).strip()
        if a == "outfit_list":
            items = store.list_outfits()
            content = "、".join(x["name"] for x in items) or "还没有套装。"
            return {"success": True, "description": "ok", "content": content, "outfits": items}
        if a == "outfit_save":
            info = store.save_outfit(name)
            text = f"保存了套装：{info['name']}。"
        elif a == "outfit_delete":
            store.delete_outfit(name)
            info, text = {"name": name}, f"删除了套装：{name}。"
        else:
            info = store.wear_outfit(name)
            text = f"换上了套装：{name}。"
        store.save()
        svc.add_day_note(text, "world_outfit")
        return {"success": True, "description": "ok", "content": text, **info}

    def _avatar_carry(self, store: WorldStore, svc: Any, a: str,
                      data: dict[str, Any], object_id: str) -> dict[str, Any]:
        if a in ("equip_bag", "bag_put", "bag_take", "bag_remove"):
            if a == "equip_bag":
                info = store.equip_bag(object_id.strip(), str(data.get("mode") or "back"))
                text = f"装备了{info['name']}（容量 {info['capacity']}）。"
            elif a == "bag_put":
                info = store.put_in_bag(object_id.strip())
                text = f"把{info['name']}放进了包里。"
            elif a == "bag_take":
                info = store.take_from_bag(object_id.strip(), str(data.get("hand") or "left"))
                text = f"从包里拿出了{info['name']}。"
            else:
                info = store.remove_bag()
                text = f"放下了{info['name']}。"
            store.save()
            svc.add_day_note(text, "world_bag")
            return {"success": True, "description": "ok", "content": text, **info}
        hand = str(data.get("hand") or "left")
        if a == "hold":
            info = store.hold_item(object_id.strip(), hand)
            text = f"拿起了{info['name']}。"
        elif a == "release":
            info = store.release_item(hand)
            text = f"放下了{info['name']}。"
        elif a == "pocket_put":
            info = store.put_in_pocket(object_id.strip())
            text = f"把{info['name']}揣进了兜里。"
        else:
            info = store.take_from_pocket(object_id.strip(), hand)
            text = f"从兜里拿出了{info['name']}。"
        store.save()
        svc.add_day_note(text, "world_hand")
        return {"success": True, "description": "ok", "content": text, **info}

    def _avatar_wear(self, store: WorldStore, svc: Any, a: str,
                     data: dict[str, Any], object_id: str) -> dict[str, Any]:
        slot = str(data.get("slot") or "")
        layer = int(data.get("layer", 0))
        if a == "wear":
            info = store.wear_item(object_id.strip(), slot, layer)
            store.save()
            svc.add_day_note(f"穿上了{info['name']}。", "world_wear")
            return {"success": True, "description": "ok",
                    "content": f"穿上了{info['name']}（{slot} 第{layer}层）。", **info}
        info = store.remove_item(slot, layer)
        store.save()
        svc.add_day_note(f"脱下了{info['name']}。", "world_remove")
        return {"success": True, "description": "ok", "content": f"脱下了{info['name']}。", **info}

    def _world_effect(self, store: WorldStore, svc: Any, a: str, payload: str,
                      object_id: str, now: float) -> dict[str, Any]:
        if a.startswith("catalog_"):
            return self._world_catalog(store, a, payload, now)
        if a in ("buy", "sell", "gift", "discard", "ledger", "rent",
                 "rental_list", "rental_return"):
            return self._world_economy(store, svc, a, payload, now)
        if a.startswith("market_"):
            return self._world_market(store, svc, a, payload, now)
        if a.startswith("order_"):
            return self._world_order(store, svc, a, payload, now)
        if a == "app_scroll":
            return self._world_catalog(store, "catalog_browse", payload, now)
        if a == "app_search":
            return self._world_catalog(store, "catalog_search", payload, now)
        if a.startswith("shop_"):
            return self._world_shop(store, svc, a, payload, now)
        if a.startswith("stock_"):
            from maimai_daily.world_stock import stock_action
            reply = stock_action(store, svc, a, payload, now)
            store.save()
            svc.save()
            return reply
        if a.startswith("service_"):
            return self._world_service(store, svc, a, payload, object_id, now)
        if a.startswith("health_"):
            return self._world_health(store, a, payload, now)
        if a.startswith("person_"):
            return self._world_people(store, svc, a, payload, now)
        if a in ("craft_define", "craft_step"): return craft_action(store, a, payload, now)
        if a == "place_item":
            from maimai_daily.world_equipment import place_loose_item
            data = json.loads(payload or "{}")
            info = place_loose_item(store, str(data.get("item_id") or ""), scene_id=object_id or None)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"把{info['name']}摆进了当前场景（占 {info['volume_l']}L）。",
                    **info}
        if a == "pack_apply":
            if not getattr(self.config.world, "auto_expand", False):
                return {"success": False, "description": "auto_expand_disabled",
                        "error": "WorldPack 需要 world.auto_expand=true。"}
            info = store.apply_pack(json.loads(payload or "{}"), now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已应用 WorldPack：{info['id']}。", **info}
        if a in ("rules_get", "rules_set"):
            if a == "rules_get":
                return {"success": True, "description": "ok",
                        "content": "已返回世界规则。", "rules": store.get_rules()}
            data = json.loads(payload or "{}")
            rules = store.set_rules(data.get("changes") or {}, now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": "世界规则已更新（有硬边界校验）。", "rules": rules}
        if a in ("weather_define", "weather_set", "weather_forecast"):
            data = json.loads(payload or "{}")
            if a == "weather_define":
                info = store.define_weather(data)
                store.save()
                return {"success": True, "description": "ok",
                        "content": f"定义了天气：{info['name']}。", "weather_def": info}
            if a == "weather_set":
                info = store.set_weather(data, now)
                store.save()
                return {"success": True, "description": "ok",
                        "content": f"现在的天气：{info['text']}。", "weather": info}
            if "entries" in data:
                entries = store.set_weather_forecast(data.get("entries") or [], now)
                store.save()
                return {"success": True, "description": "ok",
                        "content": f"已写入 {len(entries)} 条预报。", "forecast": entries}
            info = store.weather_forecast(now)
            return {"success": True, "description": "ok",
                    "content": "已返回当前天气与预报。", **info}
        if a in ("collect_snow", "make_snowman", "use_dryer"):
            return self._world_exposure(store, svc, a, payload, object_id, now)
        data = json.loads(payload or "{}")
        if a == "set_action":
            info = store.set_action(data)
            store.save()
            content = f"已保存动作：{info['id']}（{info['inputs']} 个输入，{info['outputs']} 个产出）。"
            return {"success": True, "description": "ok", "content": content, **info}
        action_id = str(data.get("action") or "").strip()
        if not action_id:
            raise ValueError("missing_action")
        info = store.use_action(action_id, object_id.strip(), now)
        store.save()
        note = info.get("note") or f"用了 {action_id}"
        svc.add_day_note(note, "world_use")
        produced = "、".join(f"{p['name']}×{p['qty']}" for p in info["produced"]) or "无"
        consumed = "、".join(f"{c['name']}×{c['qty']}" for c in info["consumed"]) or "无"
        content = f"{note}；消耗：{consumed}；产出：{produced}；清洁度 {info['cleanliness']}。"
        return {"success": True, "description": "ok", "content": content, **info}

    def _world_economy(self, store: WorldStore, svc: Any, a: str, payload: str,
                       now: float) -> dict[str, Any]:
        data = json.loads(payload or "{}")
        if a == "ledger":
            rows = store.ledger_tail(int(data.get("limit") or 20))
            s = store.ledger_summary(now=now, days=int(data.get("days") or 30), money=float(svc.engine.state.money))
            return {"success": True, "description": "ok", "content": s.pop("content"), "ledger": rows, "summary": s}
        if a == "buy":
            tid = str(data.get("type_id") or "").strip()
            entry = store.data["catalog"].get(tid)
            if entry is None:
                raise KeyError(tid)
            quote = catalog_quote(store, tid, entry, now)
            price = finite_price(data.get("price", quote["price"]))
            record_price_trade(store, tid, quote, price, now, "buy")
            money = float(svc.engine.state.money)
            if money < price:
                raise ValueError("insufficient_money")
            got = store.acquire_item({"id": data.get("item_id") or tid, "name": entry["name"],
                                      "type": tid, "attrs": entry.get("attrs")},
                                     "bought", now, amount=price,
                                     note=f"price_source={entry.get('price_source')}")
            svc.engine.state.money = round(money - price, 2)
            svc.save()
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"买了{got['item']['name']}，花 {price}，余额 {svc.engine.state.money}。",
                    **got}
        if a == "rent":
            tid = str(data.get("type_id") or "").strip()
            entry = store.data["catalog"].get(tid)
            if entry is None:
                raise KeyError(tid)
            quote = catalog_quote(store, tid, entry, now)
            price = finite_price(data.get("price", quote["price"]))
            record_price_trade(store, tid, quote, price, now, "rent")
            hours = finite_price(data.get("duration_hours", 24))
            if hours <= 0:
                raise ValueError("bad_duration")
            money = float(svc.engine.state.money)
            if money < price:
                raise ValueError("insufficient_money")
            got = store.acquire_item({"id": data.get("item_id") or tid, "name": entry["name"],
                                      "type": tid, "attrs": entry.get("attrs")}, "rented", now,
                                     amount=price, note=f"duration_hours={hours}")
            rental = store.add_rental(got["item"]["id"], entry["name"],
                                      now + hours * 3600.0, now)
            svc.engine.state.money = round(money - price, 2)
            svc.save()
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"租了{entry['name']}，{hours} 小时，付 {price}。", **got,
                    "rental": rental}
        if a == "rental_list":
            rows = store.rental_list(now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"共有 {len(rows)} 条租借。", "rentals": rows}
        if a == "rental_return":
            info = store.return_rental(str(data.get("rental_id") or ""), now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"归还了{info['name']}。", "rental": info}
        item_id = str(data.get("item_id") or object_id or "").strip()
        price = finite_price(data.get("price", 0)) if a == "sell" else 0.0
        item = store.take_loose_item(item_id)
        if a == "sell":
            svc.engine.state.money = round(float(svc.engine.state.money) + price, 2)
            svc.save()
            store.add_ledger("sold", item_id, 1, price, now)
            text = f"卖掉{item['name']}，得到 {price}。"
        elif a == "gift":
            store.add_ledger("gifted_out", item_id, 1, 0, now, str(data.get("to") or ""))
            text = f"把{item['name']}送给了别人。"
        else:
            store.add_ledger("discarded", item_id, 1, 0, now)
            text = f"丢掉了{item['name']}。"
        store.save()
        return {"success": True, "description": "ok", "content": text, "item": item}

    def _world_market(self, store: WorldStore, svc: Any, a: str,
                      payload: str, now: float) -> dict[str, Any]:
        data = json.loads(payload or "{}")
        if a == "market_list":
            info = store.add_listing(data, now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已挂单：{info['name']} {info['price']}。", "listing": info}
        if a == "market_browse":
            rows = store.browse_listings(str(data.get("query") or ""))
            return {"success": True, "description": "ok",
                    "content": "、".join(f"{r['name']} {r['price']}" for r in rows) or "没有挂单",
                    "listings": rows}
        lid = str(data.get("listing_id") or "").strip()
        entry = store.data["market_listings"].get(lid)
        if entry is None:
            raise KeyError(lid)
        price = finite_price(entry["price"])
        money = float(svc.engine.state.money)
        if money < price:
            raise ValueError("insufficient_money")
        got = store.take_listing(lid)
        acquired = store.acquire_item({"id": got["type_id"], "name": got["name"],
                                       "type": got["type_id"]}, "bought", now,
                                      amount=price, note="secondhand")
        svc.engine.state.money = round(money - price, 2)
        svc.save()
        store.save()
        return {"success": True, "description": "ok",
                "content": f"二手买了{got['name']}，{price}。", "listing": got, **acquired}

    def _world_order(self, store: WorldStore, svc: Any, a: str, payload: str,
                     now: float) -> dict[str, Any]:
        data = json.loads(payload or "{}")
        if a == "order_list":
            rows = store.order_list(now)
            notices = store.take_order_notices(now)
            store.save()
            suffix = f" 到货待取 {len(notices)} 个。" if notices else ""
            return {"success": True, "description": "ok",
                    "content": f"共 {len(rows)} 个订单。{suffix}", "orders": rows,
                    "notices": notices}
        if a == "order_place":
            tid = str(data.get("type_id") or "").strip()
            entry = store.data["catalog"].get(tid)
            if entry is None:
                raise KeyError(tid)
            quote = catalog_quote(store, tid, entry, now)
            price = finite_price(data.get("price", quote["price"]))
            record_price_trade(store, tid, quote, price, now, "order")
            fee = finite_price(data.get("shipping_fee", 0))
            total = round(price + fee, 2)
            money = float(svc.engine.state.money)
            if money < total:
                raise ValueError("insufficient_money")
            loc = str(data.get("location_id") or store.data["current_location"].get("location_id") or "")
            hours = float(data.get("eta_hours", 24))
            order = store.place_order(tid, entry["name"], price, fee, hours, loc,
                                      entry.get("attrs", {}), now)
            svc.engine.state.money = round(money - total, 2)
            svc.save()
            store.add_ledger("order_placed", order["id"], 1, total, now,
                             f"price={price};fee={fee}")
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"下单{order['name']}，共 {total}，约 {hours} 小时后到。",
                    "order": order}
        oid = str(data.get("order_id") or "").strip()
        if a == "order_change_location":
            order = store.change_order_location(oid, str(data.get("location_id") or ""), now)
            store.save()
            return {"success": True, "description": "ok", "content": "改了送达地点。", "order": order}
        if a == "order_cancel":
            order = store.cancel_order(oid, now)
            refund = float(order.get("refund", 0))
            svc.engine.state.money = round(float(svc.engine.state.money) + refund, 2)
            svc.save()
            store.add_ledger("order_cancelled", oid, 1, -refund, now)
            store.save()
            return {"success": True, "description": "ok", "content": f"已取消，退款 {refund}。", "order": order}
        got = store.pick_order(oid, now)
        store.save()
        return {"success": True, "description": "ok",
                "content": f"取到了{got['order']['name']}，已放进随身场所。", **got}

    def _world_shop(self, store: WorldStore, svc: Any, a: str, payload: str,
                    now: float) -> dict[str, Any]:
        data = json.loads(payload or "{}")
        if a == "shop_browse":
            items = store.shop_items("", now)
        elif a == "shop_search":
            items = store.shop_items(str(data.get("query") or ""), now)
        else:
            item_id = str(data.get("item_id") or "").strip()
            qty = max(1, int(data.get("qty") or 1))
            items = store.shop_items("", now)
            entry = next((x for x in items if x["id"] == item_id), None)
            if entry is None:
                raise KeyError(item_id)
            total = round(finite_price(entry["price"]) * qty, 2)
            money = float(svc.engine.state.money)
            if money < total:
                raise ValueError("insufficient_money")
            if (food_out := store.shop_food_checkout(entry, item_id, qty, total, svc, now)): return food_out
            deal = store.shop_take(item_id, qty)
            got = store.acquire_item({"id": deal["item"].get("id"), "name": deal["item"].get("name"),
                                      "type": deal["item"].get("type"), "attrs": deal["item"].get("attrs")},
                                     "bought", now, amount=total, note="shop")
            svc.engine.state.money = round(money - total, 2)
            svc.save()
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"买了{got['item']['name']}×{qty}，共 {total}，余额 {svc.engine.state.money}。",
                    **got}
        names = "、".join(f"{x['name']}×{x['stock']}（{x['price']}）" for x in items) or "没找到"
        return {"success": True, "description": "ok",
                "content": names, "items": items}

    def _world_service(self, store: WorldStore, svc: Any, a: str, payload: str,
                       object_id: str, now: float) -> dict[str, Any]:
        from maimai_daily.world_services import world_service
        return world_service(store, svc, a, payload, object_id, now)

    def _world_catalog(self, store: WorldStore, a: str, payload: str,
                       now: float) -> dict[str, Any]:
        data = json.loads(payload or "{}")
        if a == "catalog_register":
            info = store.register_item_type(data, now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已登记物品类型：{info['name']}（{info['id']}）。", **info}
        if a in ("catalog_search", "catalog_browse") or a == "catalog_list":
            query = str(data.get("query") or "") if a == "catalog_search" else ""
            category = str(data.get("category") or "")
            hits = store.catalog_search(query, category if a != "catalog_list" else "", now)
            store.save()
            names = "、".join(f"{h['name']}({h['id']})" for h in hits) or "没找到"
            return {"success": True, "description": "ok", "content": names, "results": hits}
        if a == "catalog_interact":
            info = store.catalog_interact(str(data.get("id") or ""),
                                          str(data.get("interact") or "view"), now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已更新 {info['name']}：收藏={info['favorite']}，购物车={info['in_cart']}。",
                    **info}
        removed = store.catalog_gc(now, int(data.get("ttl_days") or 30))
        store.save()
        return {"success": True, "description": "ok",
                "content": f"清理了 {len(removed)} 个长期未用的类型。", "removed": removed}

    def _world_exposure(self, store: WorldStore, svc: Any, a: str, payload: str,
                        object_id: str, now: float) -> dict[str, Any]:
        data = json.loads(payload or "{}")
        if a == "collect_snow":
            got = store.collect_snow(now)
            store.save()
            return {"success": True, "description": "ok", "content": f"收集了{got['item']['name']}。", **got}
        if a == "make_snowman":
            got = store.make_snowman(now)
            store.save()
            return {"success": True, "description": "ok", "content": "堆了个雪人。", **got}
        dryer_id = str(data.get("dryer_id") or object_id)
        fee = finite_price(store.get_rules().get("costs", {}).get("dryer_fee", 0.0))
        money = float(svc.engine.state.money)
        if money < fee:
            raise ValueError("insufficient_money")
        from maimai_daily.world_chores import chore_public, start_dryer_for_worn
        world_cfg = getattr(getattr(self, "config", None), "world", None)
        job = start_dryer_for_worn(store, dryer_id, now,
            jitter_ratio=float(getattr(world_cfg, "chore_jitter_ratio", 0.0)),
            instant=bool(getattr(world_cfg, "chore_instant", False)))
        svc.engine.state.money = round(money - fee, 2)
        svc.save()
        store.add_ledger("dryer_fee", dryer_id, 1, fee, now)
        store.save()
        return {"success": True, "description": "ok",
                "content": (f"启动烘干，预计 {job['estimated_minutes']} 分钟、实际 {job['minutes']} 分钟，"
                            f"花 {fee}；到点用 chore_list 看。"), "job": chore_public(job, now)}
    async def _world_weather(self, store: WorldStore, now: float) -> dict[str, Any]:
        if not getattr(self.config.world, "weather_enabled", False):
            return {"success": False, "description": "weather_disabled",
                    "error": "天气查询未开（world.weather_enabled=false）。"}
        wx = await asyncio.to_thread(
            get_weather, self._data_dir() / "weather_cache.json", now,
            latitude=float(self.config.world.weather_latitude),
            longitude=float(self.config.world.weather_longitude),
            ttl_seconds=max(60, int(self.config.world.weather_cache_minutes) * 60))
        if not wx:
            return {"success": False, "description": "weather_unavailable",
                    "error": "天气暂时查不到，也没有旧缓存。"}
        store = WorldStore(self._data_dir() / "world_state.json", now)
        store.data["weather"] = {"temp_c": wx.get("temp_c"), "text": wx.get("text"),
                                 "humidity": wx.get("humidity"), "fetched_at": now}
        store.save()
        suffix = "（旧缓存）" if wx.get("stale") else ""
        content = (f"{self.config.world.weather_place}天气：{wx.get('text')}，"
                   f"{wx.get('temp_c')}℃，风 {wx.get('wind_kmh')} km/h{suffix}")
        return {"success": True, "description": "ok", "content": content, "weather": wx}
