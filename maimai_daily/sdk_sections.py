"""SDK 配置 Section：从 plugin.py 拆出，避免主壳超行数预算。"""
from __future__ import annotations

from maibot_sdk import Field, PluginConfigBase


class AutonomySection(PluginConfigBase):
    idle_nudge_minutes: int = Field(default=90, description="醒着且无事时，最多隔多久轻推一次想下一步")
    max_idle_nudges_per_day: int = Field(default=0,
                                         description="每日最多自动轻推次数；0=不限（仍守90min间隔/安静时段）")
    quiet_start_hour: int = Field(default=23, description="安静时段开始（含）")
    quiet_end_hour: int = Field(default=8, description="安静时段结束（不含）")
    share_nudge_enabled: bool = Field(default=True,
                                      description="分享欲高时主动轻推（群里 reply / 可选说说）")
    share_nudge_min_urge: float = Field(default=0.55,
                                       description="主动分享提醒的 share_urge 最低值（0..1）")
    share_nudge_cooldown_minutes: int = Field(default=90,
                                              description="两次分享提醒的最短间隔（分钟）")
    share_qzone_enabled: bool = Field(default=False,
                                      description="允许发 QQ 空间说说：自发或别人明确请求（经 Maizone API；默认关）")
    share_qzone_min_urge: float = Field(default=0.45,
                                       description="分享说说提议的 share_urge 最低值（0..1）")
    share_qzone_cooldown_minutes: int = Field(default=360,
                                             description="两条说说的最短间隔（分钟）")
    share_qzone_max_per_day: int = Field(default=0,
                                        description="每天最多主动发几条说说；0=不限（默认）")
    share_qzone_remote_dedupe: bool = Field(default=True,
                                            description="发说说前读 Maizone 最近说说内容去重；拿不到登录号就放行")
    share_group_id: str = Field(default="",
                                description="群分享目标QQ群号；留空时 life_group_share 会报未配置")
    group_share_daily_min: int = Field(default=2,
                                      description="每日群分享保底目标（2，晚间不足时轻提醒）")
    group_share_daily_max: int = Field(default=5,
                                      description="每日群分享实际发出硬上限（5）")
    group_share_cooldown_minutes: int = Field(default=1,
                                            description="两次群分享的最短间隔（分钟）")
    group_share_floor_hour: int = Field(default=20,
                                       description="晚间多少点后若未达群分享保底就轻提醒")
    outreach_nudge_enabled: bool = Field(default=True,
                                        description="是否轻提醒她想想有没有想主动关心的人")
    outreach_daily_per_target: int = Field(default=1,
                                          description="每个对象每日主动开口硬上限")
    outreach_nudge_interval_minutes: int = Field(default=180,
                                                description="两次主动找人轻提醒最短间隔")
    outreach_max_nudges_per_day: int = Field(default=2,
                                            description="每天最多几次主动找人轻提醒")
    outreach_cooldown_minutes: int = Field(default=60,
                                          description="两次主动开口的最短间隔（分钟）")


class QzoneImageSection(PluginConfigBase):
    enabled: bool = Field(default=False, description="说说配图生图API开关（OpenAI兼容 images/generations）")
    base_url: str = Field(default="", description="完整的生图 endpoint（…/images/generations）")
    api_key: str = Field(default="", description="生图API key（仅部署时填，config center会脱敏）")
    model: str = Field(default="", description="生图模型名")
    size: str = Field(default="1024x1024", description="生成图片尺寸")
    timeout_seconds: int = Field(default=90, description="生图请求超时秒数（最大180）")
