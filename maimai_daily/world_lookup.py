"""life_world 的层级浏览/楼层索引响应（把格式化逻辑从 tools_world 抽出）。"""
from __future__ import annotations

from typing import Any


def hierarchy_list(store: Any, parent_id: str = "") -> dict[str, Any]:
    if parent_id:
        rows = store.scene_children(parent_id)
        names = "、".join(f"{x['name']}({x['id']})" for x in rows) or "没有子地点"
        return {"success": True, "description": "ok", "content": f"下一层：{names}",
                "scenes": rows, "parent": parent_id}
    idx = store.index()
    if not idx:
        content = "现在还没有场景。可以按人设用 life_world(action='set_scene', payload=...) 建一个。"
    else:
        shown = idx[:80]
        content = "可去的地方：" + "、".join(
            f"{' > '.join(s['path'])}({s['id']})" for s in shown)
        if len(idx) > len(shown):
            content += f" …共{len(idx)}个，传 scene_id 逐层看。"
    return {"success": True, "description": "ok", "content": content, "scenes": idx}


def hierarchy_floor_index(store: Any, scene_id: str = "") -> dict[str, Any]:
    rows = store.floor_index(scene_id)
    content = "；".join(
        f"{x['label']}：" + "、".join(l["name"] for l in x["locations"])
        for x in rows) or "这里还没有标楼层的地点。"
    return {"success": True, "description": "ok", "content": content, "floor_index": rows}
