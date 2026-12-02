import os
import multiprocessing

bind = "0.0.0.0:%s" % os.environ.get("PORT", "5000")
workers = int(os.environ.get("WEB_CONCURRENCY", multiprocessing.cpu_count() * 2 + 1))

accesslog = "-"
access_log_format = "%(m)s %(U)s status=%(s)s time=%(T)ss size=%(B)sb"

use_reloader = "SUPERDESK_RELOAD" in os.environ

# Not gunicorn's worker `timeout`: hypercorn never kills a worker stuck in a
# blocking call. This is how long a stopping worker waits for in-flight requests.
graceful_timeout = int(os.environ.get("WEB_TIMEOUT", 30))

# Restart each worker after this many requests (0 disables), against memory growth.
# The jitter keeps workers from all restarting with a cold blog cache at once.
max_requests = int(os.environ.get("WEB_MAX_REQUESTS") or 1000) or None
max_requests_jitter = int(os.environ.get("WEB_MAX_REQUESTS_JITTER") or 100)
