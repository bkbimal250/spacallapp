from django.conf import settings


def flag_enabled(name, default=False):
    return bool(getattr(settings, name, default))


def dashboard_v2_enabled():
    return flag_enabled("ENABLE_DASHBOARD_V2", True)


def redis_cache_enabled():
    return flag_enabled("ENABLE_REDIS_CACHE", True)


def background_analytics_enabled():
    return flag_enabled("ENABLE_BACKGROUND_ANALYTICS", False)


def sql_profiling_enabled():
    return flag_enabled("ENABLE_SQL_PROFILING", False)


def refresh_rotation_enabled():
    return flag_enabled("ENABLE_REFRESH_ROTATION", True)


def device_sessions_enabled():
    return flag_enabled("ENABLE_DEVICE_SESSIONS", True)


# Website leads and core missed-call reminders intentionally have no dependency here.
def doubletick_enabled():
    return flag_enabled("ENABLE_DOUBLETICK")


def bot_automation_enabled():
    return doubletick_enabled() and flag_enabled("ENABLE_BOT_AUTOMATION")


def lead_management_enabled():
    return flag_enabled("ENABLE_LEAD_MANAGEMENT")


def call_routing_enabled():
    return lead_management_enabled() and flag_enabled("ENABLE_CALL_ROUTING")


def routing_whatsapp_enabled():
    return (call_routing_enabled() and doubletick_enabled()
            and flag_enabled("ENABLE_CALL_ROUTING_WHATSAPP")
            and not flag_enabled("CALL_ROUTING_DRY_RUN", True))


def doubletick_auto_reply_enabled():
    return bot_automation_enabled() and flag_enabled("DOUBLETICK_AUTO_REPLY_ENABLED")
