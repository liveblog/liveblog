"""
Fixed-window rate limit per API token, counted in Redis on `REDIS_URL`.

Redis rather than `app.cache`, which is per process with the default simple
cache and would multiply the limit by the number of workers.
"""

import hashlib
import math
import time

import redis
from flask import current_app
from superdesk.default_settings import celery_queue as instance_prefix

WINDOW_SECONDS = 60
DEFAULT_LIMIT = 60
_CLIENT_EXTENSION = "airtime_rate_limit_redis"


def _now():
    return time.time()


def get_redis_client():
    client = current_app.extensions.get(_CLIENT_EXTENSION)
    if client is None:
        client = redis.StrictRedis.from_url(current_app.config["REDIS_URL"])
        current_app.extensions[_CLIENT_EXTENSION] = client
    return client


def check_rate_limit(token):
    """Count a call for the token; return the seconds to wait when over the limit, else None."""
    limit = int(current_app.config.get("AIRTIME_API_RATE_LIMIT") or DEFAULT_LIMIT)
    now = _now()
    window = int(now // WINDOW_SECONDS)
    seconds_left = max(1, math.ceil((window + 1) * WINDOW_SECONDS - now))
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    key = instance_prefix(f"airtime-rate:{token_hash}:{window}")

    pipeline = get_redis_client().pipeline()
    pipeline.incr(key)
    pipeline.expire(key, seconds_left)
    count = pipeline.execute()[0]

    if count > limit:
        return seconds_left
    return None
