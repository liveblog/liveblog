#!/usr/bin/env python
# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014, 2015 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license


import os
import arrow

from celery.schedules import crontab

# The Superdesk apps the server depends on, listed explicitly. superdesk-core's
# default CORE_APPS loads every newsroom app (publishing, ingest, legal archive,
# search, templates and so on) and Liveblog uses none of those.
# The order is the order superdesk-core loads them in; keep it when adding one.
CORE_APPS = [
    "apps.auth",
    "superdesk.roles",
    "superdesk.storage",
    "superdesk.backend_meta",
    "superdesk.server_config",
    "apps.client_config",
    "superdesk.attachments",
    "superdesk.upload",
    "superdesk.download",
    "superdesk.sequences",
    "superdesk.notification",
    "superdesk.data_updates",
    "superdesk.activity",
    "superdesk.audit",
    "superdesk.vocabularies",
    "superdesk.commands",
    "superdesk.media",
    "apps.preferences",
    "apps.privilege",
    # superdesk.users and apps.auth.db are replaced by liveblog.users and
    # liveblog.auth, which subclass them.
    "liveblog.auth",
]


try:
    from urllib.parse import urlparse
except ImportError:
    from urlparse import urlparse


def env(variable, fallback_value=None):
    # Get env value from env
    env_value = os.environ.get(variable, "")
    env_value = env_value.strip()
    if not env_value:
        # No env value, return fallback_value.
        return fallback_value

    if env_value == "__EMPTY__":
        # Return None for __EMPTY__.
        return ""

    if fallback_value is None:
        # Return env value if fallback is not available
        return env_value

    # Get type of fallback value.
    type_of = type(fallback_value)
    if isinstance(fallback_value, (list, tuple)):
        # Cast comma-separated env value to list.
        return [value.strip() for value in env_value.split(",")]
    elif isinstance(fallback_value, bool):
        # Cast string env value to bool.
        if env_value in ("1", "true", "True"):
            return True
        elif env_value in ("0", "false", "False"):
            return False
        else:
            return fallback_value
    else:
        # Cast env value to fallback type.
        return type_of(env_value)


ABS_PATH = os.path.abspath(os.path.dirname(__file__))
BEHAVE_TESTS_FIXTURES_PATH = os.path.join(ABS_PATH, "features", "steps", "fixtures")
XML = False
IF_MATCH = True
BANDWIDTH_SAVER = False
DATE_FORMAT = "%Y-%m-%dT%H:%M:%S+00:00"
PAGINATION_LIMIT = 200

LOG_CONFIG_FILE = env("LOG_CONFIG_FILE", "logging_config.yml")
LOG_SERVER_ADDRESS = env("LOG_SERVER_ADDRESS", "localhost")
LOG_SERVER_PORT = int(env("LOG_SERVER_PORT", 5555))

APPLICATION_NAME = env("APP_NAME", "Live Blog")
server_url = urlparse(env("SUPERDESK_URL", "http://localhost:5000/api"))
CLIENT_URL = env("SUPERDESK_CLIENT_URL", "http://localhost:9000")
# Add absolute url protocol to make sure it work with email clients
if not CLIENT_URL.startswith("http"):
    CLIENT_URL = "http:" + CLIENT_URL

URL_PROTOCOL = server_url.scheme or None
URL_PREFIX = server_url.path.lstrip("/") or ""

SERVER_NAME = server_url.netloc or None

VALIDATION_ERROR_STATUS = 400
JSON_SORT_KEYS = True

CACHE_CONTROL = "max-age=0, no-cache"

X_DOMAINS = "*"
X_MAX_AGE = 24 * 3600
X_HEADERS = [
    "Content-Type",
    "Authorization",
    "If-Match",
    "Cache-Control",
    "X-Start-Coverage",
]
X_EXPOSE_HEADERS = ["X-Go-Prep-Edits-Remaining"]

MONGO_ENABLE_MULTI_DBS = False
MONGO_DBNAME = env("MONGO_DBNAME", "liveblog")
if env("MONGO_URI"):
    MONGO_URI = env("MONGO_URI")
elif env("MONGODB_PORT"):
    MONGO_URI = "{0}/{1}".format(
        env("MONGODB_PORT").replace("tcp:", "mongodb:"), MONGO_DBNAME
    )

LEGAL_ARCHIVE_DBNAME = env("LEGAL_ARCHIVE_DBNAME", "legal_archive")
if env("LEGAL_ARCHIVE_URI"):
    LEGAL_ARCHIVE_URI = env("LEGAL_ARCHIVE_URI")
elif env("LEGAL_ARCHIVEDB_PORT"):
    LEGAL_ARCHIVE_URI = "{0}/{1}".format(
        env("LEGAL_ARCHIVEDB_PORT").replace("tcp:", "mongodb:"), LEGAL_ARCHIVE_DBNAME
    )

ELASTICSEARCH_URL = env("ELASTICSEARCH_URL", "http://localhost:9200")
ELASTICSEARCH_INDEX = env("ELASTICSEARCH_INDEX", "liveblog")
if env("ELASTIC_PORT"):
    ELASTICSEARCH_URL = env("ELASTIC_PORT").replace("tcp:", "http:")
ELASTICSEARCH_FORCE_REFRESH = env("ELASTICSEARCH_FORCE_REFRESH", "True")

REDIS_URL = env("REDIS_URL", "redis://localhost:6379")
if env("REDIS_PORT"):
    REDIS_URL = env("REDIS_PORT").replace("tcp:", "redis:")
BROKER_URL = env("CELERY_BROKER_URL", REDIS_URL)
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", REDIS_URL)
CELERY_ALWAYS_EAGER = env("CELERY_ALWAYS_EAGER", False) == "True"
# Tasks already use the "eve/json" serializer registered in superdesk.celery_app
# (AppContextTask.serializer), which handles ObjectId. In eager mode Celery >= 4.3
# ignores the task-level setting and uses this one instead.
CELERY_TASK_SERIALIZER = "eve/json"
CELERY_ACCEPT_CONTENT = ["pickle", "json"]  # it's using pickle when in eager mode
CELERY_TASK_PROTOCOL = 1

CELERY_TASK_IGNORE_RESULT = False

# Replace a Celery pool process after this many tasks, or once its peak RSS
# exceeds this many KiB (checked after each task). 0 disables either limit
# (billiard rejects 0, so it maps to None). superdesk loads this config with
# namespace="CELERY", so only CELERY_WORKER_* names reach Celery, not CELERYD_*.
CELERY_WORKER_MAX_TASKS_PER_CHILD = (
    env("CELERY_WORKER_MAX_TASKS_PER_CHILD", 1000) or None
)
CELERY_WORKER_MAX_MEMORY_PER_CHILD = (
    env("CELERY_WORKER_MAX_MEMORY_PER_CHILD", 307200) or None
)

CELERYBEAT_SCHEDULE_FILENAME = env(
    "CELERYBEAT_SCHEDULE_FILENAME", "./celerybeatschedule.db"
)
CELERYBEAT_SCHEDULE = {
    "session:gc": {"task": "apps.auth.session_purge", "schedule": crontab(minute=20)},
    "blogs:delete": {
        "task": "liveblog.blogs.tasks.remove_deleted_blogs",
        "schedule": crontab(hour="*/1"),  # run every hour
    },
    "bandwidth:update": {
        "task": "liveblog.bandwidth.tasks.fetch_bandwidth_usage",
        "schedule": crontab(minute=0, hour="*/1"),  # every hours
    },
    "billing:go_plan_starts": {
        "task": "liveblog.billing.tasks.process_go_plan_starts",
        "schedule": crontab(minute=35),
    },
    "billing:go_expiry_reminders": {
        "task": "liveblog.billing.tasks.send_go_expiry_reminders",
        "schedule": crontab(minute=40),
    },
}

# trying to fix stuff
CELERY_BEAT_SCHEDULE_FILENAME = CELERYBEAT_SCHEDULE_FILENAME
CELERY_BEAT_SCHEDULE = CELERYBEAT_SCHEDULE

SENTRY_DSN = env("SENTRY_DSN")
SENTRY_INCLUDE_PATHS = ["superdesk"]

# Cloudflare
CLOUDFLARE_URL = env("CLOUDFLARE_URL", "")
CLOUDFLARE_AUTH = env("CLOUDFLARE_AUTH", "")
CLOUDFLARE_ZONE_TAG = env("CLOUDFLARE_ZONE_TAG", "")

LIVEBLOG_ZENDESK_EMAIL = env("LIVEBLOG_ZENDESK_EMAIL", "")

INSTALLED_APPS = [
    "liveblog.notifications",
    "liveblog.tenancy",
    "liveblog.migration",
    "liveblog.core",
    "liveblog.users",
    "liveblog.liveblog_users",
    "liveblog.prepopulate",
    "liveblog.archive",
    "liveblog.blogs",
    "liveblog.posts",
    "liveblog.items",
    "liveblog.polls",
    "liveblog.languages",
    "liveblog.themes",
    "liveblog.theme_settings",
    "liveblog.client_modules",
    "liveblog.syndication",
    "liveblog.billing",
    "liveblog.freetypes",
    "liveblog.marketplace",
    "liveblog.analytics",
    "liveblog.advertisements",
    "liveblog.video_upload",
    "liveblog.instance_settings",
    "liveblog.bandwidth",
    "liveblog.support",
]

RESOURCE_METHODS = ["GET", "POST"]
ITEM_METHODS = ["GET", "PATCH", "PUT", "DELETE"]
EXTENDED_MEDIA_INFO = ["content_type", "name", "length"]
RETURN_MEDIA_AS_BASE64_STRING = False
VERSION = "_current_version"
AMAZON_CONTAINER_NAME = env("AMAZON_CONTAINER_NAME", "")
AMAZON_ACCESS_KEY_ID = env("AMAZON_ACCESS_KEY_ID", "")
AMAZON_SECRET_ACCESS_KEY = env("AMAZON_SECRET_ACCESS_KEY", "")
AMAZON_REGION = env("AMAZON_REGION", "us-east-1")
AMAZON_PROXY_SERVER = env("AMAZON_PROXY_SERVER", "")
AMAZON_SERVER = env("AMAZON_SERVER", "amazonaws.com")
AMAZON_URL_GENERATOR = env("AMAZON_URL_GENERATOR", "default")
AMAZON_SERVE_DIRECT_LINKS = True
AWS_ACCESS_KEY_ID = AMAZON_ACCESS_KEY_ID
AWS_SECRET_ACCESS_KEY = AMAZON_SECRET_ACCESS_KEY
S3_BUCKET_NAME = AMAZON_CONTAINER_NAME
S3_USE_HTTPS = False
FLASK_ASSETS_USE_S3 = False
AMAZON_S3_SUBFOLDER = env("AMAZON_S3_SUBFOLDER", None)
USE_S3 = FLASK_ASSETS_USE_S3


SUPPORTED_LANGUAGES = {
    "languages": {
        "en": "english",
        "fr": "french",
        "de": "deutsch",
        "fi": "finnish",
        "nl": "nederlands",
        "no": "norsk",
        "cs": "čeština",
        "ro": "română",
    }
}

RENDITIONS = {
    "picture": {
        #  The resolution for small displays.
        "thumbnail": {"width": 480, "height": 320},
        # The resolution for full hd and retina.
        "viewImage": {"width": 1280, "height": 720},
        # The original image is resize to this resolution.
        "baseImage": {"width": 1920, "height": 1080},
    },
    "avatar": {
        "thumbnail": {"width": 60, "height": 60},
        "viewImage": {"width": 200, "height": 200},
    },
}

SERVER_DOMAIN = "localhost"

BCRYPT_GENSALT_WORK_FACTOR = int(env("BCRYPT_GENSALT_WORK_FACTOR", 12))
RESET_PASSWORD_TOKEN_TIME_TO_LIVE = int(
    env("RESET_PASS_TTL", 1)
)  # The number of days a token is valid
# The number of days an activation token is valid
ACTIVATE_ACCOUNT_TOKEN_TIME_TO_LIVE = int(env("ACTIVATE_TTL", 7))

# email server
MAIL_SERVER = env("MAIL_SERVER", "smtp.googlemail.com")
MAIL_PORT = env("MAIL_PORT", 465)
MAIL_USE_TLS = env("MAIL_USE_TLS", False)
MAIL_USE_SSL = env("MAIL_USE_SSL", False)
MAIL_USERNAME = env("MAIL_USERNAME", "liveblogsf@gmail.com")
MAIL_PASSWORD = env("MAIL_PASSWORD", "fabric2010")
MAIL_FROM = env("MAIL_FROM", "liveblogsf@gmail.com")
MAIL_SUPPRESS_SEND = env("MAIL_SUPPRESS_SEND", False)
ADMINS = [MAIL_FROM]

# LDAP settings
LDAP_SERVER = env("LDAP_SERVER", "")  # Ex: ldap://sourcefabric.org
LDAP_SERVER_PORT = env("LDAP_SERVER_PORT", 389)

# Fully Qualified Domain Name. Ex: sourcefabric.org
LDAP_FQDN = env("LDAP_FQDN", "")

# LDAP_BASE_FILTER limit the base filter to the security group. Ex: OU=Superdesk Users,dc=sourcefabric,dc=org
LDAP_BASE_FILTER = env("LDAP_BASE_FILTER", "")

# change the user depending on the LDAP directory structure
LDAP_USER_FILTER = env(
    "LDAP_USER_FILTER", "(&(objectCategory=user)(objectClass=user)(sAMAccountName={}))"
)

# LDAP User Attributes to fetch. Keys would be LDAP Attribute Name and Value would be Supderdesk Model Attribute Name
LDAP_USER_ATTRIBUTES = {
    "givenName": "first_name",
    "sn": "last_name",
    "displayName": "display_name",
    "mail": "email",
    "ipPhone": "phone",
}

if LDAP_SERVER:
    INSTALLED_APPS.append("apps.auth.ldap")
else:
    INSTALLED_APPS.append("liveblog.auth")

SUPERDESK_TESTING = env("SUPERDESK_TESTING", "false").lower() == "true"

# Debugging state, this is used when generating theme embed files default `false`.
LIVEBLOG_DEBUG = env("LIVEBLOG_DEBUG", "false").lower() == "true"

EMBED_PROTOCOL = env("EMBED_PROTOCOL", "http://" if LIVEBLOG_DEBUG else "https://")

# The number of minutes since the last update of the Mongo auth object after which it will be deleted
SESSION_EXPIRY_MINUTES = 240

# The number of minutes before spiked items purged
SPIKE_EXPIRY_MINUTES = 300

# The number of minutes before content items purged
# akin.tolga 06/01/2014: using a large value (30 days) for the time being
CONTENT_EXPIRY_MINUTES = 43200

# This setting can be used to apply a limit on the elastic search queries, it is a limit per shard.
# A value of -1 indicates that no limit will be applied.
# If for example the elastic has 5 shards and you wish to limit the number of search results to 1000 then set the value
# to 200 (1000/5).
MAX_SEARCH_DEPTH = -1

WS_HOST = env("WSHOST", "0.0.0.0")
WS_PORT = env("WSPORT", "5100")

# Defines default value for Source to be set for manually created articles
DEFAULT_SOURCE_VALUE_FOR_MANUAL_ARTICLES = env(
    "DEFAULT_SOURCE_VALUE_FOR_MANUAL_ARTICLES", "Liveblog"
)

# Defines default value for Priority to be set for manually created articles
DEFAULT_PRIORITY_VALUE_FOR_MANUAL_ARTICLES = env(
    "DEFAULT_PRIORITY_VALUE_FOR_MANUAL_ARTICLES", 3
)

# Defines default value for Urgency to be set for manually created articles
DEFAULT_URGENCY_VALUE_FOR_MANUAL_ARTICLES = env(
    "DEFAULT_URGENCY_VALUE_FOR_MANUAL_ARTICLES", 3
)

ORGANIZATION_NAME = "Sourcefabric"
ORGANIZATION_NAME_ABBREVIATION = "SF"

# Syndication Global Settings
SYNDICATION_CELERY_MAX_RETRIES = env("SYNDICATION_CELERY_MAX_RETRIES", 5)
SYNDICATION_CELERY_COUNTDOWN = env("SYNDICATION_CELERY_COUNTDOWN", 60)
SYNDICATION_EXCLUDED_ITEMS = env(
    "SYNDICATION_EXCLUDED_ITEMS", ("Advertisement Local", "Advertisement Remote")
)
SYNDICATION_LIMIT_POSTS_SENT_TO_CONSUMER = env(
    "SYNDICATION_LIMIT_POSTS_SENT_TO_CONSUMER", 50
)

# S3 Blog Publishing Settings
S3_CELERY_MAX_RETRIES = env("SYNDICATION_CELERY_MAX_RETRIES", 5)
S3_CELERY_COUNTDOWN = env("SYNDICATION_CELERY_COUNTDOWN", 60)

# Marketplace Settings
MARKETPLACE_APP_URL = env(
    "MARKETPLACE_APP_URL", "https://lb-market.lab.sourcefabric.org/api"
)

# Settings related to subscription levels
SUBSCRIPTION_LEVEL_GO = "liveblog-go"
SUBSCRIPTION_LEVEL_SOLO = "solo"
SUBSCRIPTION_LEVEL_TEAM = "team"
SUBSCRIPTION_LEVEL_NETWORK = "network"

SUBSCRIPTION_LEVELS = [
    SUBSCRIPTION_LEVEL_GO,
    SUBSCRIPTION_LEVEL_SOLO,
    SUBSCRIPTION_LEVEL_TEAM,
    SUBSCRIPTION_LEVEL_NETWORK,
]
# Levels available via Stripe (network is self-hosted only)
STRIPE_BILLABLE_LEVELS = {
    SUBSCRIPTION_LEVEL_GO,
    SUBSCRIPTION_LEVEL_SOLO,
    SUBSCRIPTION_LEVEL_TEAM,
}

# Per-tenant level is stored in the tenant document and read by FeaturesService.
SUBSCRIPTION_LEVEL = env("SUBSCRIPTION_LEVEL", SUBSCRIPTION_LEVEL_NETWORK)

# Stripe billing (optional — leave unset to disable Stripe integration)
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", "")

# When true, users must have an active Stripe subscription to access the app.
# After registration, users without a subscription are redirected to Checkout.
# Stripe subscription level is read from Product metadata, not Price IDs.
STRIPE_BILLING_REQUIRED = env("STRIPE_BILLING_REQUIRED", False)

STRIPE_PRICING_URL = env("STRIPE_PRICING_URL", "https://liveblog.pro/en/pricing/")

# Offer to extend a Go plan, in the app and by email, this many hours before it ends.
GO_EXPIRY_WARNING_HOURS = int(env("GO_EXPIRY_WARNING_HOURS", 24))

# A first LiveBlog Go purchase does not start the plan at once. The days start
# when the tenant starts coverage, at the scheduled coverage start of their
# blog, or at the latest this many days after the payment.
GO_PREP_CAP_DAYS = int(env("GO_PREP_CAP_DAYS", 30))

# A Go purchase made more than this many days after the previous Go plan
# expired is treated like a first purchase (a new event with its own
# preparation period). Within the gap it extends the plan at once.
GO_NEW_EVENT_GAP_DAYS = int(env("GO_NEW_EVENT_GAP_DAYS", 7))

# How many days before that automatic start the tenant owner is emailed.
GO_PREP_CAP_WARNING_DAYS = int(env("GO_PREP_CAP_WARNING_DAYS", 3))

# Before the plan starts the tenant may have this many posts go live and make
# this many edits to live posts. Going past either starts the plan
# (liveblog/billing/prep.py).
GO_PREP_MAX_POSTS = int(env("GO_PREP_MAX_POSTS", 1))
GO_PREP_FREE_EDITS = int(env("GO_PREP_FREE_EDITS", 5))

# Google Ads conversion tracking for signups and purchases. Disabled while the
# tag id is empty. The labels come from the conversion actions in Google Ads.
GOOGLE_ADS_TAG_ID = env("GOOGLE_ADS_TAG_ID", "")
GOOGLE_ADS_SIGNUP_LABEL = env("GOOGLE_ADS_SIGNUP_LABEL", "")
GOOGLE_ADS_PURCHASE_LABEL = env("GOOGLE_ADS_PURCHASE_LABEL", "")

# Self-service sign-up: POST /api/register and the "Create an account" link on
# the login screen. Off unless set, so a dedicated instance does not let anyone
# create a tenant on it. CLI commands that create tenants are not affected.
REGISTRATION_ENABLED = env("REGISTRATION_ENABLED", False)

# Identifies the Terms of Use a new account agrees to at registration. It is
# stored with every acceptance record, so it has to change whenever the
# published terms change.
TERMS_VERSION = env("TERMS_VERSION", "2018-03-09")

# Settings to NO_TAKES for PACKAGES in ARCHIVE
NO_TAKES = True

# Blog embeds S3 publishing options.
S3_PUBLISH_BLOGSLIST = env("S3_PUBLISH_BLOGSLIST", True)

# Superdesk-core related settings.
CONTENTAPI_URL = None

# Temp uploaded themes directory.
UPLOAD_THEMES_DIRECTORY = env(
    "UPLOAD_THEMES_DIRECTORY", os.path.join(ABS_PATH, "themes")
)

# Compiled jinja2 templates path for SEO themes.
COMPILED_TEMPLATES_PATH = env(
    "COMPILED_TEMPLATES_PATH", os.path.join(ABS_PATH, ".jinja2")
)

DEFAULT_THEME_DATE_FORMAT = env("DEFAULT_THEME_DATE_FORMAT", "D. MMMM YYYY HH:mm")
DEFAULT_THEME_TIMEZONE = env("DEFAULT_THEME_TIMEZONE", arrow.now().format("ZZZ"))

# TTL for editing post flag (seconds). Default: 5 hours
EDIT_POST_FLAG_TTL = int(env("EDIT_POST_FLAG_TTL", 5 * 60 * 60))

# list of URLs where the hooks would be trigger too. POST only for now
# This should be comma separated string like: 'example.com, domain.com'
TRIGGER_HOOK_URLS = env("TRIGGER_HOOK_URLS", [])

# will add a watermark to the live embed timeline with liveblog logo
ACTIVATE_WATERMARK = env("ACTIVATE_WATERMARK", False)

# numbers of days to remove blogs after marked for deletion
DAYS_REMOVE_DELETED_BLOGS = int(env("DAYS_REMOVE_DELETED_BLOGS", 3))

# using Flask-Cache. Using `simple` as default for simple or local environments
# See https://flask-caching.readthedocs.io/en/latest/#configuring-flask-caching for more info
LIVEBLOG_CACHE_TYPE = env("LIVEBLOG_CACHE_TYPE", "simple")

# used if LIVEBLOG_CACHE_TYPE='redis' otherwise is ignored
LIVEBLOG_CACHE_REDIS_URL = env("LIVEBLOG_CACHE_REDIS_URL", "redis://localhost:6379/0")

# original_creator in posts and items used to be a string. This has been changed to avoid extra api hits
# to complete author information. Next setting is to enable a workaround to behave like before to avoid
# breaking the Liveblog Reporter app
MOBILE_APP_WORKAROUND = env("MOBILE_APP_WORKAROUND", False)

APM_SERVER_URL = env("APM_SERVER_URL")
APM_SECRET_TOKEN = env("APM_SECRET_TOKEN")

HIDE_USERS_SENSITIVE_DATA = env("HIDE_USERS_SENSITIVE_DATA", False)
