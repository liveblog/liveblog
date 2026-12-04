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
import superdesk.flask  # noqa: F401 (patches flask for Quart, must run before any flask import)
import flask
import flask_s3
import settings
from flask_caching import Cache
from version import __version__
from elastic_apm import setup_apm
from liveblog.blogs import bloglist_assets_blueprint, bloglist_blueprint
from liveblog.blogs.embeds import embed_blueprint
from liveblog.common import BlogCache
from liveblog.syndication.producer import producers_blueprint
from liveblog.syndication.consumer import consumers_blueprint
from liveblog.syndication.syndication import syndication_blueprint
from liveblog.syndication.blogs import blogs_blueprint as syndication_blogs_blueprint
from liveblog.marketplace.marketer import marketers_blueprint
from liveblog.analytics.analytics import analytics_blueprint
from liveblog.items.items import drag_and_drop_blueprint
from liveblog.client_modules.client_modules import (
    blog_posts_blueprint,
    voting_blueprint,
)
from liveblog.advertisements.advertisements import advertisements_blueprint
from liveblog.video_upload.video_upload import video_upload_blueprint
from liveblog.instance_settings.instance_settings import instance_settings_blueprint
from liveblog.bandwidth.bandwidth import bandwidth_blueprint
from liveblog.auth.registration import registration_blueprint

from superdesk.factory import get_app as superdesk_app
from superdesk.default_settings import celery_queue as instance_prefix


def get_media_storage_class(config):
    """Liveblog's S3 storage when a bucket is configured, else None for core's default (GridFS)."""
    if config.get("AMAZON_CONTAINER_NAME"):
        from liveblog.blogs.storage import LiveblogAmazonMediaStorage

        return LiveblogAmazonMediaStorage
    return None


def get_app(config=None):
    """App factory.

    :param config: configuration that can override config from `settings.py`
    :return: a new SuperdeskEve app instance
    """
    if config is None:
        config = {}

    config["APP_ABSPATH"] = os.path.abspath(os.path.dirname(__file__))

    for key in dir(settings):
        if key.isupper():
            config.setdefault(key, getattr(settings, key))

    media_storage = get_media_storage_class(config)

    config["DOMAIN"] = {}
    config["SENTRY_CONFIG"] = {"release": __version__}
    config["SENTRY_NAME"] = settings.ELASTICSEARCH_INDEX

    # Note: liveblog.auth.init_app() overrides app.auth with LiveBlogTokenAuth
    # as superdesk does it too to override Eve's default TokenAuth
    app = superdesk_app(config, media_storage)

    # Tenant context middleware
    @app.before_request
    def set_tenant_context():
        """
        Set up tenant context for each request.

        Tenant is accessed lazily via flask.g.user.tenant_id, so no
        explicit setup needed here. This middleware is a placeholder
        for future tenant validation logic.
        """
        # Skip tenant checks for public/system endpoints
        if flask.request.path.startswith(("/health", "/ping", "/embed")):
            return

        # Tenant context is available via get_tenant_id() throughout request
        pass

    setup_apm(app, settings.ELASTICSEARCH_INDEX)

    # Flask-Caching names its backends by class, LIVEBLOG_CACHE_TYPE keeps the short names.
    cache_backends = {"simple": "SimpleCache", "redis": "RedisCache"}
    cache_type = settings.LIVEBLOG_CACHE_TYPE
    cache_config = {"CACHE_TYPE": cache_backends.get(cache_type, cache_type)}
    if cache_type == "redis":
        cache_config.update(
            {
                "CACHE_REDIS_URL": settings.LIVEBLOG_CACHE_REDIS_URL,
                "CACHE_KEY_PREFIX": instance_prefix("_lb-cache_"),
            }
        )

    app.cache = Cache(app, config=cache_config)
    app.blog_cache = BlogCache(cache=app.cache)

    # Amazon S3 support.
    s3 = flask_s3.FlaskS3()
    s3.init_app(app)

    # Embed feature.
    app.register_blueprint(embed_blueprint)

    # Embed bloglist.
    app.register_blueprint(bloglist_assets_blueprint)
    app.register_blueprint(bloglist_blueprint)

    # Analytics.
    app.register_blueprint(analytics_blueprint)

    # Advertisements.
    app.register_blueprint(advertisements_blueprint)

    # Syndication feature.
    app.register_blueprint(producers_blueprint)
    app.register_blueprint(consumers_blueprint)
    app.register_blueprint(syndication_blueprint)
    app.register_blueprint(syndication_blogs_blueprint)

    # Marketplace.
    app.register_blueprint(marketers_blueprint)

    # Drag and drop
    app.register_blueprint(drag_and_drop_blueprint)

    # New posts endpoint
    app.register_blueprint(blog_posts_blueprint)

    # Voting endpoint
    app.register_blueprint(voting_blueprint)

    # Video upload endpoint
    app.register_blueprint(video_upload_blueprint)

    # Instance setting endpoint
    app.register_blueprint(instance_settings_blueprint)

    # Bandwidth endpoint
    app.register_blueprint(bandwidth_blueprint)

    # Registration endpoint
    app.register_blueprint(registration_blueprint)

    return app


if __name__ == "__main__":
    debug = True
    host = "0.0.0.0"
    port = int(os.environ.get("PORT", "5000"))
    app = get_app()
    app.run(host=host, port=port, debug=debug, use_reloader=debug)
