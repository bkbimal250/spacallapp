from .test_tasks import *
ENABLE_DOUBLETICK = False
ENABLE_BOT_AUTOMATION = False
ENABLE_LEAD_MANAGEMENT = False
ENABLE_CALL_ROUTING = False
ENABLE_CALL_ROUTING_WHATSAPP = False
DOUBLETICK_AUTO_REPLY_ENABLED = False
DOUBLETICK_WEBHOOK_SECRET = "shutdown-test-secret"

MIDDLEWARE = ["apps.monitoring.middleware.RequestIDMiddleware", "apps.monitoring.middleware.APIMetricsMiddleware", *MIDDLEWARE]
ENABLE_API_OBSERVABILITY = True
API_OBSERVABILITY_PATH_PREFIXES = ["/api/v1/dashboard/"]
