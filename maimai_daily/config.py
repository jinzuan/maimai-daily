"""麦麦琐事配置：开源默认继承宿主，可显式切到独立模型。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import tomllib
from typing import Any


@dataclass
class IdentityConfig:
    mode: str = "inherit"  # inherit -> 读 MaiBot 昵称/人设；fallback -> display_name


@dataclass
class LLMConfig:
    mode: str = "inherit_host"  # inherit_host / custom
    task_name: str = ""  # inherit_host 时选用的 MaiBot 模型任务名
    provider: str = "openai-compatible"
    base_url: str = ""
    api_key: str = ""
    model: str = ""

    def validate(self) -> None:
        if self.mode not in ("inherit_host", "custom"):
            raise ValueError("llm.mode 只能是 inherit_host 或 custom")
        if self.mode == "custom" and not (self.base_url and self.model and self.api_key):
            raise ValueError("llm.mode=custom 时必须填写 base_url、model、api_key")
        if self.mode == "inherit_host" and not self.task_name:
            # 空任务名交给宿主走默认任务；允许但仍提示
            pass


@dataclass
class AccessConfig:
    admin_ids: list[str] = field(default_factory=list)
    plugin_allowlist: list[str] = field(default_factory=list)
    plugin_blacklist: list[str] = field(default_factory=list)


@dataclass
class SelfServiceConfig:
    enabled: bool = False
    max_disk_mb: int = 128
    max_runtime_seconds: int = 300
    allow_network: bool = False


@dataclass
class PluginSettings:
    name: str = "suda_daily_life"
    config_version: str = "0.1.0"
    enabled: bool = False
    display_name: str = "麦麦"
    timezone: str = "Asia/Shanghai"
    data_dir: str = ""


@dataclass
class TargetsConfig:
    stream_ids: list[str] = field(default_factory=list)


@dataclass
class StatsConfig:
    enabled: bool = True


@dataclass
class WorldConfig:
    enabled: bool = False
    auto_expand: bool = False
    social_enabled: bool = False
    npc_mode: str = "encounter"
    npc_daily_auto_simulations: int = 2
    weather_enabled: bool = False
    weather_place: str = "北京"
    weather_latitude: float = 39.9042
    weather_longitude: float = 116.4074
    weather_cache_minutes: int = 30
    chore_jitter_ratio: float = 0.10
    chore_instant: bool = False
    facility_fee_enabled: bool = True


@dataclass
class AutonomyConfig:
    idle_nudge_minutes: int = 90
    max_idle_nudges_per_day: int = 0
    quiet_start_hour: int = 23
    quiet_end_hour: int = 8
    share_nudge_enabled: bool = True
    share_nudge_min_urge: float = 0.55
    share_nudge_cooldown_minutes: int = 90
    share_qzone_enabled: bool = False
    share_qzone_min_urge: float = 0.45
    share_qzone_cooldown_minutes: int = 360
    share_qzone_max_per_day: int = 0
    share_qzone_remote_dedupe: bool = True
    share_group_id: str = ""
    group_share_daily_min: int = 2
    group_share_daily_max: int = 5
    group_share_cooldown_minutes: int = 1
    group_share_floor_hour: int = 20
    outreach_nudge_enabled: bool = True
    outreach_daily_per_target: int = 1
    outreach_nudge_interval_minutes: int = 180
    outreach_max_nudges_per_day: int = 2
    outreach_cooldown_minutes: int = 60


@dataclass
class MemoryConfig:
    day_chars: int = 8400
    month_chars: int = 7200
    year_chars: int = 6000
    longterm_chars: int = 3000
    public_chars: int = 6000


@dataclass
class AdminConfig:
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 18765
    token: str = ""
    allow_lan: bool = False
    ai_enabled: bool = False
    ai_token: str = ""
    ai_write: bool = False
    observer_public: bool = False
    observer_block_ips: list[str] = field(default_factory=list)
    observer_host_key: str = ""


@dataclass
class HealthConfig:
    cycle_enabled: bool = False
    profile_sex: str = ""
    profile_age: int = 0
    cycle_min_age: int = 15
    aging_enabled: bool = False
    chronic_enabled: bool = False


@dataclass
class ProviderConfig:
    enabled: bool = False
    enabled_ids: list[str] = field(default_factory=list)


@dataclass
class QzoneImageConfig:
    enabled: bool = False
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    size: str = "1024x1024"
    timeout_seconds: int = 90


@dataclass
class DailyConfig:
    plugin: PluginSettings = field(default_factory=PluginSettings)
    identity: IdentityConfig = field(default_factory=IdentityConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    access: AccessConfig = field(default_factory=AccessConfig)
    self_service: SelfServiceConfig = field(default_factory=SelfServiceConfig)
    targets: TargetsConfig = field(default_factory=TargetsConfig)
    stats: StatsConfig = field(default_factory=StatsConfig)
    world: WorldConfig = field(default_factory=WorldConfig)
    autonomy: AutonomyConfig = field(default_factory=AutonomyConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    admin: AdminConfig = field(default_factory=AdminConfig)
    health: HealthConfig = field(default_factory=HealthConfig)
    providers: ProviderConfig = field(default_factory=ProviderConfig)
    qzone_image: QzoneImageConfig = field(default_factory=QzoneImageConfig)

    def validate(self) -> None:
        self.llm.validate()
        if self.self_service.max_disk_mb <= 0 or self.self_service.max_runtime_seconds <= 0:
            raise ValueError("self_service 资源上限必须为正数")
        if str(self.world.npc_mode or "encounter").lower() not in ("off", "encounter", "advanced"):
            raise ValueError("world.npc_mode 只能是 off/encounter/advanced")
        if not 0 <= int(self.world.npc_daily_auto_simulations) <= 24:
            raise ValueError("world.npc_daily_auto_simulations 需在 0..24")

    def plugin_permitted(self, plugin_id: str) -> bool:
        if plugin_id in self.access.plugin_blacklist:
            return False
        if self.access.plugin_allowlist:
            return plugin_id in self.access.plugin_allowlist
        return True


def load_config(path: str | Path) -> DailyConfig:
    raw: dict[str, Any] = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    def pick(section: str, cls: type[Any]) -> Any:
        return cls(**{k: v for k, v in (raw.get(section) or {}).items() if k in cls.__dataclass_fields__})
    cfg = DailyConfig(
        plugin=pick("plugin", PluginSettings),
        identity=pick("identity", IdentityConfig),
        llm=pick("llm", LLMConfig),
        access=pick("access", AccessConfig),
        self_service=pick("self_service", SelfServiceConfig),
        targets=pick("targets", TargetsConfig),
        stats=pick("stats", StatsConfig),
        world=pick("world", WorldConfig),
        autonomy=pick("autonomy", AutonomyConfig),
        memory=pick("memory", MemoryConfig),
        admin=pick("admin", AdminConfig),
        health=pick("health", HealthConfig),
        providers=pick("providers", ProviderConfig),
        qzone_image=pick("qzone_image", QzoneImageConfig),
    )
    return cfg
