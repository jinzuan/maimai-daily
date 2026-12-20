"""life_self_extension 工具：只做提案/审计/状态；不执行代码，不开放生产。"""
from __future__ import annotations

from typing import Any

from maibot_sdk import Tool

from maimai_daily.self_extension import SelfServiceBoundary


class SelfServiceToolsMixin:
    @Tool(
        "life_self_extension",
        brief_description="自助扩展边界：查看/提交提案/撤回（默认关，不执行代码）",
        detailed_description=("只记录结构化提案与审计，不写文件到生产、不执行模型代码、不启用 provider。"
                              "默认 self_service.enabled=false 拒绝；管理员开启也只能提交提案。"
                              "runner_available 永远为 false。" ),
        parameters={
            "action": {"type": "string", "required": True,
                       "description": "status / list / propose / withdraw"},
            "title": {"type": "string", "description": "提案标题 (propose)"},
            "summary": {"type": "string", "description": "提案说明 (propose)"},
            "requested_caps": {"type": "string",
                               "description": "申请的权限，逗号分隔 (propose)，如 network,files"},
            "note": {"type": "string", "description": "备注"},
            "request_id": {"type": "string", "description": "要撤回的提案 id (withdraw)"},
        },
    )
    async def tool_life_self_extension(self, action: str = "status", title: str = "",
                                       summary: str = "", requested_caps: str = "",
                                       note: str = "", request_id: str = "",
                                       **kwargs: Any) -> dict[str, Any]:
        del kwargs
        action = (action or "status").strip().lower()
        boundary = SelfServiceBoundary(self._data_dir(), self.config)
        if action == "status":
            return {"success": True, "description": "ok",
                    "content": "自助扩展默认关；只存提案，不执行代码。", **boundary.status()}
        if action == "list":
            rows = boundary.list()
            return {"success": True, "description": "ok",
                    "content": f"共 {len(rows)} 条自助扩展提案。", "requests": rows}
        if action == "propose":
            caps = [x.strip() for x in (requested_caps or "").replace("，", ",").split(",")
                    if x.strip()]
            try:
                info = boundary.propose({"title": title, "summary": summary,
                                         "requested_caps": caps, "note": note})
            except PermissionError:
                return {"success": False, "description": "self_service_disabled",
                        "error": "self_service.enabled 默认关，管理员开启后才能提交提案。"}
            except ValueError as exc:
                return {"success": False, "description": "bad_request", "error": str(exc)}
            return {"success": True, "description": "ok",
                    "content": "已记录提案（等待管理员审核；没有执行任何代码）。",
                    "request": info, "runner_available": False}
        if action == "withdraw":
            try:
                ok = boundary.withdraw(request_id)
            except PermissionError:
                return {"success": False, "description": "self_service_disabled",
                        "error": "self_service.enabled 默认关。"}
            return {"success": bool(ok), "description": "ok" if ok else "not_found",
                    "content": "已撤回提案。" if ok else "没有可撤回的提案。"}
        return {"success": False, "description": "bad_action",
                "error": "action 只支持 status/list/propose/withdraw。"}
