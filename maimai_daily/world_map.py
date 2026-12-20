"""轻量世界地图：场景坐标 + 距离。1 坐标单位 = 20 米；未知的新场景回退到层级步数。"""
from __future__ import annotations

from math import hypot
from typing import Any

MAP_UNIT_M = 20.0
SCENE_SPEED = {"walk": 65.0, "run": 120.0, "cycle": 170.0}

# 城市五区围绕市中心；校园内部按实际步行关系简化为一张小地图。
SCENE_COORDS: dict[str, tuple[float, float]] = {
    "suotifeixu": (50.0, 30.0),
    "suotifeixu_university": (30.0, 16.0),
    "wutong": (16.0, 28.0),
    "downtown": (70.0, 29.0),
    "old_town": (40.0, 47.0),
    "riverside": (78.0, 46.0),
    "home": (22.0, 9.0), "dorm_yard": (20.0, 10.0), "acid_room": (23.0, 7.0),
    "suda_room": (25.0, 8.0), "bathroom": (21.0, 6.0),
    "campus": (30.0, 20.0), "canteen": (36.0, 14.0), "library": (24.0, 18.0),
    "track": (40.0, 21.0), "clinic": (26.0, 12.0), "store": (35.0, 20.0),
    "snack_street": (39.0, 14.0), "classroom_building": (29.0, 24.0),
    "classroom_305": (29.0, 25.0), "classroom_206": (31.0, 25.0),
    "downtown_bookstore": (72.0, 27.0), "old_town_market": (41.0, 48.0),
    "riverside_walk": (76.0, 48.0), "quanneng_department": (22.0, 23.0),
}


def distance_m(from_id: str, to_id: str) -> float | None:
    a = SCENE_COORDS.get(str(from_id))
    b = SCENE_COORDS.get(str(to_id))
    if a is None or b is None:
        return None
    return round(hypot(a[0] - b[0], a[1] - b[1]) * MAP_UNIT_M, 1)


def travel_minutes(distance: float, mode: str, skill: float) -> int:
    speed = SCENE_SPEED.get(str(mode), SCENE_SPEED["walk"])
    return max(1, round(distance / (speed * (0.75 + 0.25 * min(1.0, float(skill))))))


def map_data(store: Any, current_id: str = "") -> dict[str, Any]:
    points = []
    for sid, scene in store.data.get("scenes", {}).items():
        pos = SCENE_COORDS.get(sid)
        row = {"id": sid, "name": scene.get("name", sid), "tier": scene.get("tier", ""),
               "kind": scene.get("kind", ""), "current": sid == current_id}
        if pos is not None:
            row["x"], row["y"] = pos
            d = distance_m(current_id, sid) if current_id else None
            if d is not None:
                row["distance_m"] = round(d)
        points.append(row)
    edges = [{"parent": str(s.get("parent_id") or ""), "child": sid}
             for sid, s in store.data.get("scenes", {}).items()
             if s.get("parent_id") in store.data.get("scenes", {})]
    return {"unit_m": MAP_UNIT_M, "points": points, "edges": edges,
            "current": current_id, "mapped": sum(1 for p in points if "x" in p)}
