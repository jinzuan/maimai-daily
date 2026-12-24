"""麦麦琐事 MaiBot 适配壳（第一版，仅 life_status；未上线）。
核心状态机、记忆账本与宿主能力适配分别在 maimai_daily/ 中；这里只做 SDK 接线。
"""
from __future__ import annotations
import asyncio
from datetime import datetime
import json
import logging
from pathlib import Path
import sys
import time
from typing import Any
from zoneinfo import ZoneInfo
from maibot_sdk import Field, MaiBotPlugin, PluginConfigBase
# 插件 runner 不会自动把插件目录放进 sys.path；核心包随插件目录一起部署。
_PLUGIN_DIR = Path(__file__).resolve().parent
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))
from maimai_daily.service import DailyService
from maimai_daily.data_safety import ensure_data_dir_safe, resolve_data_dir, FREE_OPEN_NOTICE
from maimai_daily.admin_server import AdminServer, build_dashboard
from maimai_daily.admin_config import ConfigCenter
from maimai_daily.persona_fit import admin_op
from maimai_daily.observer_store import observer_settings
from maimai_daily.world import WorldStore
from maimai_daily.watcher import DailyWatcherMixin
from maimai_daily.timeutil import set_default_tz
from maimai_daily.sdk_sections import AutonomySection, QzoneImageSection
from maimai_daily.tools_memory import MemoryToolsMixin
from maimai_daily.tools_world import WorldToolsMixin
from maimai_daily.tools_life import LifeToolsMixin; from maimai_daily.tools_courses import CourseToolsMixin
from maimai_daily.sleep_catchup import SleepCatchupMixin
from maimai_daily.tools_sleep_review import SleepReviewToolsMixin
from maimai_daily.tools_health import HealthToolsMixin
from maimai_daily.tools_people import PeopleToolsMixin
from maimai_daily.providers import ProviderRegistry, MockProvider
from maimai_daily.tools_provider import ProviderToolsMixin
from maimai_daily.tools_self_extension import SelfServiceToolsMixin
from maimai_daily.tools_food import FoodToolsMixin
logger = logging.getLogger(__name__)
# 约定：broad except 只用于 SDK 回调/工具边界兜底（返回结构化错误或让 watcher 不退出）；
# 状态机、判定纯函数内部不要吞异常。新增 broad except 受 tests/test_quality.py 基线约束。

class PluginSection(PluginConfigBase):
    name: str = Field(default="suda_daily_life", description="插件名")
    config_version: str = Field(default="0.1.0", description="配置版本")
    enabled: bool = Field(default=False, description="总开关，默认关闭")
    display_name: str = Field(default="麦麦", description="MaiBot 昵称读不到时的回退名")
    timezone: str = Field(default="Asia/Shanghai", description="生活线时区")
    data_dir: str = Field(default="", description="持久化目录；留空用插件目录下 data")

class IdentitySection(PluginConfigBase):
    mode: str = Field(default="inherit", description="inherit 读宿主昵称/人设；fallback 用 display_name")

class LLMSection(PluginConfigBase):
    mode: str = Field(default="inherit_host", description="inherit_host 套用 MaiBot 模型任务；custom 独立配置")
    task_name: str = Field(default="", description="MaiBot 模型任务名")
    provider: str = Field(default="openai-compatible", description="custom 独立模型 provider")
    base_url: str = Field(default="", description="custom 独立模型端点")
    api_key: str = Field(default="", description="custom 独立模型 key（部署时填）")
    model: str = Field(default="", description="custom 模型名")

class AccessSection(PluginConfigBase):
    admin_ids: list[str] = Field(default_factory=list, description="管理员身份")
    plugin_allowlist: list[str] = Field(default_factory=list, description="providers/插件白名单")
    plugin_blacklist: list[str] = Field(default_factory=list, description="providers/插件黑名单")

class SelfServiceSection(PluginConfigBase):
    enabled: bool = Field(default=False, description="自助扩展，默认关闭")
    max_disk_mb: int = Field(default=128, description="自助扩展磁盘上限 MB")
    max_runtime_seconds: int = Field(default=300, description="自助扩展单次运行上限秒")
    allow_network: bool = Field(default=False, description="自助扩展网络权限")

class TargetsSection(PluginConfigBase):
    stream_ids: list[str] = Field(default_factory=list, description="允许承接生活线主动提醒的聊天流")

class StatsSection(PluginConfigBase):
    enabled: bool = Field(default=True, description="生存数值展示开关；关闭保留数据")

class WorldSection(PluginConfigBase):
    enabled: bool = Field(default=False, description="生活圈场景世界开关（可选重模块）")
    auto_expand: bool = Field(default=False, description="按需模型生成新场景开关")
    social_enabled: bool = Field(default=False, description="NPC 互动影响社交电量/心情（模拟，默认关）")
    npc_mode: str = Field(default="encounter", description="NPC模拟档位：off/encounter(默认相遇)/advanced(并行人生)")
    npc_daily_auto_simulations: int = Field(default=2, description="advanced 档每天自动模拟NPC人生的次数；主动找不占")
    weather_enabled: bool = Field(default=False, description="是否允许查询天气（默认关，显式开才联网）")
    weather_place: str = Field(default="北京", description="天气地点显示名（默认北京）")
    weather_latitude: float = Field(default=39.9042, description="天气纬度（默认北京）")
    weather_longitude: float = Field(default=116.4074, description="天气经度（默认北京）")
    weather_cache_minutes: int = Field(default=30, description="天气缓存分钟数")
    chore_jitter_ratio: float = Field(default=0.10, description="家务浮动时间比例 0..0.5；0=不浮动")
    chore_instant: bool = Field(default=False, description="家务瞬时完成（用户可配置全局覆盖）")
    facility_fee_enabled: bool = Field(default=True, description="是否按设施功率扣电费；学校全包等场景可关")

class MemorySection(PluginConfigBase):
    day_chars: int = Field(default=8400, description="每日小结层总字数容量（含近7天，可调）")
    month_chars: int = Field(default=7200, description="月索引层总字数容量（可调）")
    year_chars: int = Field(default=6000, description="年索引层总字数容量（可调）")
    longterm_chars: int = Field(default=3000, description="长期索引层总字数容量（可调，不按时间到期）")
    public_chars: int = Field(default=6000, description="公开版每日小结层总字数容量（可调）")

class AdminSection(PluginConfigBase):
    enabled: bool = Field(default=False, description="只读本机后台开关（默认关）")
    host: str = Field(default="127.0.0.1", description="监听地址，默认仅本机回环")
    port: int = Field(default=18765, description="只读后台端口")
    token: str = Field(default="", description="Bearer 访问令牌；空则拒绝启动")
    allow_lan: bool = Field(default=False, description="允许绑定非回环地址（默认不允许）")
    ai_enabled: bool = Field(default=False, description="AI 维护接口开关（默认关）")
    ai_token: str = Field(default="", description="AI 的 Bearer 令牌（默认只读）")
    ai_write: bool = Field(default=False, description="AI 令牌是否允许写维护操作")
    observer_public: bool = Field(default=False, description="观察层是否免密钥公开（默认否）")
    observer_block_ips: list[str] = Field(default_factory=list, description="观察层来源拦截 IP")
    observer_host_key: str = Field(default="", description="观察层宿主机解锁 key")

class HealthSection(PluginConfigBase):
    cycle_enabled: bool = Field(default=False,
                                description="周期记录开关（配置显式开即同意；需女性+年龄门槛）")
    profile_sex: str = Field(default="", description="档案性别：female/male/other/unspecified")
    profile_age: int = Field(default=0, description="档案年龄（仅用于周期记录年龄门槛）")
    cycle_min_age: int = Field(default=15, description="周期记录最低年龄")
    aging_enabled: bool = Field(default=False, description="可选：老化发展（默认关，用户自己勾）")
    chronic_enabled: bool = Field(default=False, description="可选：慢病风险发展（默认关，不是诊断）")

class ProviderSection(PluginConfigBase):
    enabled: bool = Field(default=False, description="体验/创作 provider 总开关（默认关）")
    enabled_ids: list[str] = Field(default_factory=list,
                                   description="允许的 provider id；空=全部（仍受黑名单限制）")

class DailyLifeConfig(PluginConfigBase):
    plugin: PluginSection = Field(default_factory=PluginSection)
    identity: IdentitySection = Field(default_factory=IdentitySection)
    llm: LLMSection = Field(default_factory=LLMSection)
    access: AccessSection = Field(default_factory=AccessSection)
    self_service: SelfServiceSection = Field(default_factory=SelfServiceSection)
    targets: TargetsSection = Field(default_factory=TargetsSection)
    stats: StatsSection = Field(default_factory=StatsSection)
    world: WorldSection = Field(default_factory=WorldSection)
    autonomy: AutonomySection = Field(default_factory=AutonomySection)
    memory: MemorySection = Field(default_factory=MemorySection)
    admin: AdminSection = Field(default_factory=AdminSection)
    health: HealthSection = Field(default_factory=HealthSection)
    providers: ProviderSection = Field(default_factory=ProviderSection)
    qzone_image: QzoneImageSection = Field(default_factory=QzoneImageSection)

class DailyLifePlugin(SleepCatchupMixin, SleepReviewToolsMixin, DailyWatcherMixin, MemoryToolsMixin,
                     WorldToolsMixin, LifeToolsMixin, CourseToolsMixin, HealthToolsMixin, PeopleToolsMixin,
                     ProviderToolsMixin,
                      SelfServiceToolsMixin, FoodToolsMixin, MaiBotPlugin):
    config_model = DailyLifeConfig

    async def on_load(self) -> None:
        self._service: DailyService | None = None
        self._watch_task: asyncio.Task | None = None
        self._admin_server: AdminServer | None = None
        self._admin_refresh_task: asyncio.Task | None = None
        self._loop = asyncio.get_running_loop()
        ensure_data_dir_safe(self._data_dir())
        self._config_center = ConfigCenter(self.config, self._data_dir(),
                                           on_change=self._on_admin_config_change)
        self._config_center.apply_overrides(); self._timezone()
        self._prepare_provider_registry()
        await self._open_service()
        self._apply_saved_model_choice()
        self._ensure_watch_task()
        self._restart_admin()
        logger.info("麦麦琐事适配壳已装载；%s", FREE_OPEN_NOTICE)

    async def on_unload(self) -> None:
        if getattr(self, "_admin_server", None) is not None:
            self._stop_admin()
        for attr in ("_admin_refresh_task", "_watch_task"):
            task = getattr(self, attr, None)
            if task is not None:
                task.cancel()
        self._service = None
        logger.info("麦麦琐事适配壳已卸载")

    async def on_config_update(self, scope: str, config_data: dict, version: str) -> None:
        logger.info("麦麦琐事配置更新 scope=%s version=%s", scope, version)
        ensure_data_dir_safe(self._data_dir())
        if getattr(self, "_config_center", None) is None:
            self._config_center = ConfigCenter(self.config, self._data_dir(),
                                               on_change=self._on_admin_config_change)
        else:
            self._config_center.config = self.config
        self._config_center.apply_overrides()
        self._prepare_provider_registry()
        await self._open_service()
        self._apply_saved_model_choice()
        self._ensure_watch_task()
        self._restart_admin()

    def _timezone(self) -> ZoneInfo:
        try: tz = ZoneInfo(self.config.plugin.timezone)
        except Exception: tz = ZoneInfo("Asia/Shanghai")
        set_default_tz(tz); return tz

    def _data_dir(self) -> Path:
        return resolve_data_dir(self.config.plugin.data_dir,
                                Path(__file__).resolve().parent)

    def _prepare_provider_registry(self) -> None:
        from maimai_daily.hooks import HookBus
        from maimai_daily.provider_ext import load_external_providers
        cfg = getattr(self.config, "providers", None)
        allowed = list(getattr(cfg, "enabled_ids", []) or [])
        blocked = list(getattr(self.config.access, "plugin_blacklist", []) or [])
        registry = ProviderRegistry(enabled=bool(getattr(cfg, "enabled", False)),
                                    allowed_ids=allowed, blocklist=blocked)
        registry.register(MockProvider())
        self._provider_registry = registry
        self._hook_bus = HookBus()  # rebuild: disabled/removed extensions lose old hooks
        allow_plugins = list(getattr(self.config.access, "plugin_allowlist", []) or [])
        permitted = (lambda pid: pid in allow_plugins) if allow_plugins else None
        load_external_providers(registry, self._data_dir(), permitted, self._hook_bus)

    def _apply_saved_model_choice(self) -> None:
        """加载管理端/麦麦选过的宿主模型任务，持久化在插件数据目录。"""
        try:
            choice = json.loads((self._data_dir() / "llm_choice.json").read_text(encoding="utf-8"))
            task = str(choice.get("task_name") or "").strip()
            if task:
                self.config.llm.mode = "inherit_host"
                self.config.llm.task_name = task
        except (OSError, ValueError, TypeError):
            pass

    def _today(self) -> str:
        return datetime.now(self._timezone()).strftime("%Y-%m-%d")

    async def _open_service(self) -> None:
        if not self.config.plugin.enabled:
            self._service = None
            return
        try:
            svc = DailyService.open(self._data_dir(), today=self._today(), clock=time.time)
            svc.facility_fee_enabled = bool(self.config.world.facility_fee_enabled)
            svc.memory.set_budgets(
                day=int(self.config.memory.day_chars), month=int(self.config.memory.month_chars),
                year=int(self.config.memory.year_chars), longterm=int(self.config.memory.longterm_chars),
                public=int(self.config.memory.public_chars))
            svc.save()
            self._service = svc
        except Exception:
            logger.exception("麦麦琐事状态打开失败")
            self._service = None

    def _stop_admin(self) -> None:
        server = getattr(self, "_admin_server", None)
        self._admin_server = None
        if server is not None:
            try:
                server.stop()
            except (OSError, RuntimeError):
                pass

    def _restart_admin(self) -> None:
        self._stop_admin()
        cfg = self.config.admin
        if not cfg.enabled or self._service is None:
            return
        if not cfg.token:
            logger.warning("只读后台未启动：admin.token 为空")
            return
        if len(cfg.token) < 16:
            logger.warning("只读后台未启动：admin.token 少于 16 字符")
            return
        if cfg.host not in ("127.0.0.1", "localhost", "::1") and not cfg.allow_lan:
            logger.warning("只读后台未启动：非回环地址需要 allow_lan=true")
            return
        def snapshot() -> dict[str, Any]:
            svc = self._service
            if svc is None:
                raise ValueError("service_not_ready")
            now = time.time()
            now_dt = datetime.now(self._timezone())
            store = WorldStore(self._data_dir() / "world_state.json", now)
            return build_dashboard(svc, store, now, now_dt.month, now_dt.hour,
                                   str(self._timezone()), self._data_dir())

        try:
            ai_token = cfg.ai_token if getattr(cfg, "ai_enabled", False) else ""
            if ai_token and len(ai_token) < 16:
                logger.warning("AI 维护接口未开：ai_token 少于 16 字符")
                ai_token = ""
            server = AdminServer(cfg.host, int(cfg.port), cfg.token, snapshot,
                                 config_center=self._config_center,
                                 ai_token=ai_token,
                                 ai_write=bool(getattr(cfg, "ai_write", False)),
                                 maintenance=self._ai_maintenance,
                                 **observer_settings(cfg, self._data_dir()))
            info = server.start()
            self._admin_server = server
            logger.info("只读后台已启动 host=%s port=%s", info["host"], info["port"])
        except (OSError, ValueError, TypeError, RuntimeError):
            logger.warning("只读后台启动失败 host=%s port=%s", cfg.host, cfg.port)

    def _on_admin_config_change(self, rows: list[dict[str, Any]]) -> None:
        loop = getattr(self, "_loop", None)
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._schedule_admin_refresh)

    def _schedule_admin_refresh(self) -> None:
        self._admin_refresh_task = asyncio.create_task(self._refresh_after_admin_config())

    async def _refresh_after_admin_config(self) -> None:
        await self._open_service()
        self._apply_saved_model_choice()
        self._prepare_provider_registry()
        self._ensure_watch_task()

    def _ensure_watch_task(self) -> None:
        if not self.config.plugin.enabled:
            if self._watch_task is not None and not self._watch_task.done():
                self._watch_task.cancel()
                self._watch_task = None
            return
        if self._watch_task is None or self._watch_task.done():
            self._watch_task = asyncio.create_task(self._watch_loop())

    async def _proactive_due(self, intent: str, reason: str) -> bool:
        intent = self._with_feelings(intent)
        targets = [x.strip() for x in self.config.targets.stream_ids if str(x).strip()]
        if not targets:
            return False
        delivered = False
        for stream_id in targets:
            try:
                await self.ctx.maisaka.proactive.trigger(
                    stream_id=stream_id, intent=intent, reason=reason,
                    metadata={"source": "suda.daily-life"},
                )
                delivered = True
            except Exception:
                logger.warning("麦麦琐事到期提醒投递失败 reason=%s", reason)
        return delivered

    def _ai_maintenance(self, op: str, payload: dict[str, Any]) -> dict[str, Any]:
        if op.startswith(("personafit_", "guardian_")):
            return admin_op(self, op, payload)
        if op == "clear_weather_cache":
            path = self._data_dir() / "weather_cache.json"
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            return {"cleared": "weather_cache"}
        if op == "rollback_config":
            return self._config_center.undo(payload.get("seq"))
        if op == "reload_service":
            loop = getattr(self, "_loop", None)
            if loop is None or loop.is_closed():
                raise RuntimeError("no_event_loop")
            loop.call_soon_threadsafe(self._schedule_admin_refresh)
            return {"queued": True}
        raise ValueError("unknown_op")

def create_plugin() -> DailyLifePlugin:
    return DailyLifePlugin()
