"""外部体验/创作 provider 契约（开源扩展点；默认全部禁用）。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass
class Candidate:
    id: str
    title: str
    provider: str
    author: str = ""
    tags: list[str] = field(default_factory=list)
    duration_minutes: int = 0
    summary: str = ""
    source_url: str = ""


@dataclass
class ExperienceResult:
    id: str
    title: str
    provider: str
    summary: str = ""
    tags: list[str] = field(default_factory=list)
    duration_minutes: int = 0
    source_ref: str = ""
    shareable_ref: str = ""


@dataclass
class ShareIntent:
    provider: str
    ref: str
    note: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class ExperienceProvider(Protocol):
    """具体视频/音乐/阅读/创作实现独立维护，不并入核心。"""

    id: str

    async def discover(self, *, query: str = "", limit: int = 5) -> list[Candidate]:
        ...

    async def start(self, candidate_id: str) -> str:
        """返回 job_id；实际下载/转写/创作由 provider 负责。"""
        ...

    async def poll(self, job_id: str) -> dict[str, Any]:
        """返回 {status, result?: ExperienceResult, share_intent?: ShareIntent}。"""
        ...

    async def cancel(self, job_id: str) -> bool:
        ...


@runtime_checkable
class CommentProvider(Protocol):
    """可选能力：小批量、可分页的评论；全部是外部不可信数据。"""

    async def fetch_comments(self, candidate_id: str, *, cursor: str = "",
                             limit: int = 5) -> dict[str, Any]:
        ...


@runtime_checkable
class CreationProvider(Protocol):
    """可选能力：建模/画画/音乐等创作；原始文件由 provider 自己管理。"""

    async def create(self, prompt: str, *, style: str = "") -> dict[str, Any]:
        ...

    async def poll_creation(self, job_id: str) -> dict[str, Any]:
        ...


class ProviderRegistry:
    """默认关；只有 enabled + 白名单（空=全允许）+ 不在黑名单才可调用。"""

    def __init__(self, *, enabled: bool = False, allowed_ids: list[str] | None = None,
                 blocklist: list[str] | None = None):
        self.enabled = bool(enabled)
        self.allowed_ids = list(allowed_ids or [])
        self.blocklist = set(blocklist or [])
        self._providers: dict[str, Any] = {}

    def register(self, provider: Any) -> None:
        pid = str(getattr(provider, "id", "")).strip()
        if not pid:
            raise ValueError("provider_id_required")
        self._providers[pid] = provider

    def is_allowed(self, provider_id: str) -> bool:
        if not self.enabled or provider_id in self.blocklist:
            return False
        return not self.allowed_ids or provider_id in self.allowed_ids

    def list(self) -> list[dict[str, Any]]:
        rows = []
        for pid, provider in self._providers.items():
            rows.append({"id": pid, "enabled": self.is_allowed(pid),
                         "comments": callable(getattr(provider, "fetch_comments", None)),
                         "creation": callable(getattr(provider, "create", None))})
        return rows

    def get(self, provider_id: str) -> Any:
        provider = self._providers.get(provider_id)
        if provider is None:
            raise KeyError(provider_id)
        if not self.is_allowed(provider_id):
            raise PermissionError("provider_disabled")
        return provider

    async def discover(self, provider_id: str, query: str = "", limit: int = 5) -> list[Any]:
        return list(await self.get(provider_id).discover(
            query=query, limit=max(1, min(int(limit), 10))))

    async def start(self, provider_id: str, candidate_id: str) -> str:
        return str(await self.get(provider_id).start(candidate_id))

    async def poll(self, provider_id: str, job_id: str) -> dict[str, Any]:
        return dict(await self.get(provider_id).poll(job_id))

    async def cancel(self, provider_id: str, job_id: str) -> bool:
        return bool(await self.get(provider_id).cancel(job_id))

    async def comments(self, provider_id: str, candidate_id: str, cursor: str = "",
                       limit: int = 5) -> dict[str, Any]:
        provider = self.get(provider_id)
        fn = getattr(provider, "fetch_comments", None)
        if not callable(fn):
            raise ValueError("provider_no_comments")
        return dict(await fn(candidate_id, cursor=cursor, limit=max(1, min(int(limit), 10))))

    async def create(self, provider_id: str, prompt: str, style: str = "") -> dict[str, Any]:
        provider = self.get(provider_id)
        fn = getattr(provider, "create", None)
        if not callable(fn):
            raise ValueError("provider_no_creation")
        return dict(await fn(prompt, style=style))

    async def poll_creation(self, provider_id: str, job_id: str) -> dict[str, Any]:
        provider = self.get(provider_id)
        fn = getattr(provider, "poll_creation", None)
        if not callable(fn):
            raise ValueError("provider_no_creation")
        return dict(await fn(job_id))


class MockProvider:
    """开源示例/测试用 provider：只在显式开启且白名单允许时可用。"""

    id = "mock"

    async def discover(self, *, query: str = "", limit: int = 5) -> list[Candidate]:
        return [Candidate(id="mock-1", title="示例歌单：安静的一小时", provider="mock",
                          author="示例作者", tags=["示例"], duration_minutes=60,
                          summary="用于接口测试的示例候选"),
                Candidate(id="mock-2", title="示例短片", provider="mock",
                          tags=["示例"], duration_minutes=12,
                          summary="用于接口测试的示例候选")][:max(1, int(limit))]

    async def start(self, candidate_id: str) -> str:
        if not candidate_id:
            raise ValueError("candidate_id_required")
        return f"mock-job:{candidate_id}"

    async def poll(self, job_id: str) -> dict[str, Any]:
        return {"status": "done", "result": ExperienceResult(
            id=job_id, title="示例歌单：安静的一小时", provider="mock",
            summary="听完了，整体很安静", tags=["示例"], duration_minutes=60,
            shareable_ref="mock://playlist/1")}

    async def cancel(self, job_id: str) -> bool:
        return True

    async def fetch_comments(self, candidate_id: str, *, cursor: str = "",
                             limit: int = 5) -> dict[str, Any]:
        return {"items": [{"text": "这是示例评论，不是真实用户数据"}][:max(1, int(limit))],
                "next_cursor": ""}

    async def create(self, prompt: str, *, style: str = "") -> dict[str, Any]:
        return {"job_id": "mock-create:1", "status": "done"}

    async def poll_creation(self, job_id: str) -> dict[str, Any]:
        return {"status": "done", "summary": "示例创作完成", "shareable_ref": "mock://art/1"}


def plain_payload(value: Any, depth: int = 0) -> Any:
    """将 provider 返回值转成有界的纯数据，防外部内容撑爆上下文。"""
    if depth > 6:
        return "…"
    if is_dataclass(value):
        return plain_payload(asdict(value), depth + 1)
    if isinstance(value, dict):
        return {str(k)[:80]: plain_payload(v, depth + 1) for k, v in list(value.items())[:30]}
    if isinstance(value, (list, tuple)):
        return [plain_payload(v, depth + 1) for v in list(value)[:20]]
    if isinstance(value, str):
        return value[:500] + ("…" if len(value) > 500 else "")
    return value
