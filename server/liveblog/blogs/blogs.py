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

import json
import logging
import datetime

from bson.objectid import ObjectId
from flask import current_app as app
from superdesk import get_resource_service
from superdesk.activity import add_activity
from superdesk.emails import send_email
from superdesk.flask import render_template
from superdesk.preferences import get_user_notification_preferences
from superdesk.errors import SuperdeskApiError
from superdesk.notification import push_notification
from superdesk.resource import Resource
from superdesk.users.services import is_admin
from superdesk.utc import utcnow
from liveblog.syndication.exceptions import ProducerAPIError

from liveblog.common import get_user, update_dates_for
from liveblog.tenancy.service import TenantAwareService
from liveblog.tenancy.filters import tenant_elastic_filter
from settings import (
    DAYS_REMOVE_DELETED_BLOGS,
    TRIGGER_HOOK_URLS,
)

from .schema import blogs_schema
from .utils import can_delete_blog
from .tasks import (
    delete_blog_embeds_on_s3,
    publish_blog_embed_on_s3,
    publish_blog_embeds_on_s3,
    post_auto_output_creation,
)

from liveblog.utils.hooks import trigger_hooks, build_hook_data, events

logger = logging.getLogger("superdesk")


class BlogsResource(Resource):
    datasource = {
        "source": "blogs",
        "search_backend": "elastic",
        "elastic_filter_callback": tenant_elastic_filter,
        "default_sort": [("_updated", -1)],
    }

    item_methods = ["GET", "PATCH", "PUT", "DELETE"]
    privileges = {"POST": "blogs", "PATCH": "blogs", "PUT": "blogs", "DELETE": "blogs"}

    schema = blogs_schema


def _member_ids(members):
    return [
        member if isinstance(member, ObjectId) else member["user"] for member in members
    ]


async def notify_members(blog, blog_url, recipients):
    if not recipients:
        return
    await add_activity(
        "liveblog:add",
        "you have been added as a member",
        resource=None,
        item=blog,
        item_slugline=blog.get("title"),
        notify=recipients,
    )
    await send_email_to_added_members(blog, recipients, blog_url)


async def send_email_to_added_members(blog, recipients, blog_url):
    recipients_email = []
    for user in recipients:
        user_id = user if isinstance(user, ObjectId) else user["user"]
        user_doc = get_resource_service("liveblog_users").find_one(
            req=None, _id=ObjectId(user_id)
        )
        if user_doc and get_user_notification_preferences(user_doc)["email"]:
            recipients_email.append(user_doc["email"])

    if recipients_email:
        await _send_invitation_email(blog["title"], blog_url, recipients_email)


async def _send_invitation_email(title, blog_url, recipients):
    app_name = app.config["APPLICATION_NAME"]
    subject = await render_template("invited_members_subject.txt", app_name=app_name)
    text_body = await render_template(
        "invited_members.txt", app_name=app_name, link=blog_url, title=title
    )
    html_body = await render_template(
        "invited_members.html", app_name=app_name, link=blog_url, title=title
    )

    if not app.config.get("SUPERDESK_TESTING", False):
        await send_email.delay(
            subject=subject,
            sender=app.config["ADMINS"][0],
            recipients=recipients,
            text_body=text_body,
            html_body=html_body,
        )


def _wants_creator_embedded(req):
    try:
        embedded = json.loads(getattr(req, "embedded", None) or "{}")
    except ValueError:
        return False
    return isinstance(embedded, dict) and bool(embedded.get("original_creator"))


def _creator_as_object_id(blog):
    """
    Blogs store `original_creator` as a string, and Eve embeds a referenced
    document only when its `_id` equals the reference, type included.
    """
    creator = blog.get("original_creator")
    if isinstance(creator, str) and ObjectId.is_valid(creator):
        blog["original_creator"] = ObjectId(creator)


class BlogService(TenantAwareService):
    notification_key = "blog"

    def get(self, req, lookup):
        blogs = super().get(req, lookup)
        if _wants_creator_embedded(req):
            # The Elasticsearch cursor holds its documents in a list.
            for blog in getattr(blogs, "docs", []):
                _creator_as_object_id(blog)
        return blogs

    def on_create(self, docs):
        super().on_create(docs)
        self._check_max_active(len(docs))
        for doc in docs:
            update_dates_for(doc)
            doc["original_creator"] = str(get_user().get("_id"))

            # Set the blog_preferences by merging given preferences with global_prefs.
            global_prefs = get_resource_service("global_preferences").get_global_prefs()
            preferences = global_prefs.copy()
            preferences.update(doc.get("blog_preferences", {}))

            doc["blog_preferences"] = preferences

            embed_height_key = "embed_height_responsive_default"
            if embed_height_key not in preferences:
                doc["blog_preferences"][embed_height_key] = True

            # If "start_date" is set to None, change the value to utcnow().
            if doc["start_date"] is None:
                doc["start_date"] = utcnow()

    async def on_created_async(self, docs):
        # Core's activity log is async, so members are notified only for writes
        # through the async service path, which the REST API uses.
        for blog in docs:
            recipients = _member_ids(blog.get("members", []))
            await self._notify_members(blog, recipients)

    def on_created(self, docs):
        for blog in docs:
            blog_id = str(blog["_id"])
            # Publish on s3 if possible and save the public_url in the blog.
            publish_blog_embed_on_s3.apply_async(args=[blog], countdown=2)
            # Notify client with websocket.
            push_notification(self.notification_key, created=1, blog_id=blog_id)
            self._auto_create_output(blog)

            # trigger hooks if there are any hook configured
            if TRIGGER_HOOK_URLS:
                author = get_resource_service("liveblog_users").find_one(
                    req=None, _id=ObjectId(blog["original_creator"])
                )
                if author:
                    hook_data = build_hook_data(
                        events.BLOG_CREATED,
                        blog_url=self._blog_url(blog["_id"]),
                        user_email=author.get("email", ""),
                    )
                    trigger_hooks(hook_data)

    def find_one(self, req, checkUser=True, **lookup):
        doc = super().find_one(req, **lookup)

        if doc is None:
            return None

        # check if the current user has permission to open a blog
        if checkUser and not is_admin(get_user()):
            # get members ids
            members = [str(m["user"]) for m in doc.get("members", [])]
            # add owner id to members
            members.append(doc.get("original_creator"))
            # check if current user belongs to members, and raise an exeption if not
            if str(get_user().get("_id")) not in members:
                roles = get_resource_service("roles").find_one(
                    req=None, _id=get_user().get("role")
                )
                if not roles:
                    raise SuperdeskApiError.forbiddenError(
                        message="you do not have permission to open this blog"
                    )
        if _wants_creator_embedded(req):
            _creator_as_object_id(doc)
        return doc

    def on_update(self, updates, original):
        blog_status = updates.get("blog_status")
        if blog_status == "open" and original["blog_status"] == "closed":
            self._check_max_active(1)

        updates["versioncreated"] = utcnow()
        updates["version_creator"] = str(get_user().get("_id"))
        syndication_enabled = updates.get("syndication_enabled")
        out = get_resource_service("syndication_out").find({"blog_id": original["_id"]})

        if syndication_enabled is False and out.count():
            raise SuperdeskApiError.forbiddenError(
                message="Cannot disable syndication: blog has active consumers."
            )

        # If archiving a blog, remove any syndication in records
        if blog_status == "closed":
            self.stop_blog_syndication(original["_id"])
            self.make_embed_unavailable_if_needed(original)

        # we mark the time to later remove it with celery beat if status is deleted
        # use this below for local devel purposes
        # remove_not_before = utcnow() + datetime.timedelta(seconds=DAYS_REMOVE_DELETED_BLOGS)
        remove_not_before = utcnow() + datetime.timedelta(
            days=DAYS_REMOVE_DELETED_BLOGS
        )
        updates["delete_not_before"] = (
            remove_not_before if blog_status == "deleted" else None
        )

        # If missing, set "start_date" to original post "_created" value.
        if not updates.get("start_date") and original["start_date"] is None:
            updates["start_date"] = original["_created"]

    async def on_updated_async(self, updates, original):
        blog = original.copy()
        blog.update(updates)
        added = [
            member
            for member in updates.get("members", [])
            if member not in original.get("members", [])
        ]
        await self._notify_members(blog, _member_ids(added))

    async def _notify_members(self, blog, recipients):
        # The blog is already stored and this runs before the sync hook: a failed
        # notification must not stop the rest of the write.
        try:
            await notify_members(blog, self._blog_url(blog["_id"]), recipients)
        except Exception:
            logger.exception(
                'Could not notify the members of blog "{}"'.format(blog["_id"])
            )

    def on_updated(self, updates, original):
        original_id = str(original["_id"])
        # Invalidate cache for updated blog.
        app.blog_cache.invalidate(original_id)
        # Send notifications,
        push_notification("blogs", updated=1)
        blog = original.copy()
        blog.update(updates)

        if "blog_preferences" in updates:
            # Update blog embed
            theme_name = updates["blog_preferences"].get("theme")
            if theme_name:
                publish_blog_embeds_on_s3.apply_async(
                    args=[blog], kwargs={"save": True}, countdown=2
                )

    def on_delete(self, doc):
        # Prevent delete of blog if blog has consumers
        if not can_delete_blog(doc):
            raise SuperdeskApiError.forbiddenError(
                message="Cannot delete syndication: blog has active consumers."
            )

        blog = get_resource_service("client_blogs").find_one(req=None, _id=doc["_id"])
        delete_blog_embeds_on_s3.apply_async(args=[blog], countdown=2)

    def on_deleted(self, doc):
        # Invalidate cache for updated blog.
        blog_id = str(doc["_id"])
        app.blog_cache.invalidate(blog_id)

        # Remove syndication on blog post delete.
        syndication_out = get_resource_service("syndication_out")
        lookup = {"blog_id": blog_id}
        syndication_out.delete_action(lookup)

        self.stop_blog_syndication(blog_id)

        # Send notifications.
        push_notification("blogs", deleted=1)

    def _blog_url(self, blog_id):
        return "{}/#/liveblog/edit/{}".format(app.config["CLIENT_URL"], blog_id)

    def _check_max_active(self, increment):
        active = self.find({"blog_status": "open"})
        current_blogs = active.count() + increment

        if app.features.is_limit_reached("blogs", current_blogs):
            raise SuperdeskApiError.forbiddenError(
                message="Cannot add another active blog."
            )

    def make_embed_unavailable_if_needed(self, blog):
        """
        Triggers the publishing of the blog's embed which will render a 'not available'
        message if the subscription plan is limited and the blog is archived or deleted.
        """
        if app.config.get("SUPERDESK_TESTING"):
            return

        if not app.features.is_enabled("archived_blogs_available"):
            publish_blog_embeds_on_s3.apply_async(args=[blog], countdown=2)

    def stop_blog_syndication(self, blog_id):
        """
        Stop syndication when archiving or deleting a blog
        """

        syndication_in_service = get_resource_service("syndication_in")
        syndication_ins = syndication_in_service.find({"blog_id": blog_id})
        producers = get_resource_service("producers")
        for syndication_in in syndication_ins:
            producer_id = syndication_in["producer_id"]
            producer_blog_id = syndication_in["producer_blog_id"]
            try:
                response = producers.unsyndicate(
                    producer_id,
                    producer_blog_id,
                    syndication_in["blog_id"],
                    json_loads=False,
                )
            except ProducerAPIError:
                logger.warning(
                    'Producer "{}" responded with error when deleting syndication blog "{}"'.format(
                        producer_id, producer_blog_id
                    )
                )

            if response.status_code != 204:
                logger.warning(
                    'Producer "{}" responded with code "{}" when deleting blog "{}"'.format(
                        producer_id, response.status_code, producer_blog_id
                    )
                )
            else:
                syndication_in_service.delete_action(
                    lookup={"_id": syndication_in["_id"]}
                )

    def _auto_create_output(self, blog):
        # Create output channel automatically using runtime theme settings
        theme_name = blog.get("blog_preferences", {}).get("theme")
        if not theme_name:
            return

        theme_settings_service = get_resource_service("theme_settings")
        theme_settings = theme_settings_service.get_settings_for_blog(blog, theme_name)

        if theme_settings and theme_settings.get("outputChannel"):
            output_name = theme_settings.get("outputChannelName", "Default output")
            output_data = [
                {
                    "name": output_name,
                    "blog": ObjectId(str(blog["_id"])),
                    "theme": theme_settings.get("outputChannelTheme", "amp"),
                }
            ]

            post_auto_output_creation.apply_async(args=[output_data], countdown=3)
