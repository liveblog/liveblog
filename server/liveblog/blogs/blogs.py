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

import logging
import datetime

from bson.objectid import ObjectId
from flask import current_app as app
from flask import render_template
from superdesk import get_resource_service
from superdesk.activity import add_activity
from superdesk.emails import send_email
from superdesk.errors import SuperdeskApiError
from superdesk.notification import push_notification
from superdesk.resource import Resource
from superdesk.users.services import is_admin
from superdesk.utc import utcnow
from liveblog.syndication.exceptions import ProducerAPIError

from liveblog.common import get_user, update_dates_for
from liveblog.instance_settings.features_service import check_user_management_enabled
from liveblog.tenancy.service import TenantAwareService
from liveblog.tenancy.filters import tenant_elastic_filter
from settings import (
    DAYS_REMOVE_DELETED_BLOGS,
    TRIGGER_HOOK_URLS,
)

from .schema import blogs_schema
from .utils import (
    can_delete_blog,
    check_station_blog_change,
    check_station_writable,
    is_airtime_blog,
    station_writes_allowed,
)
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

    mongo_indexes = {
        "airtime_station_id_1": (
            [("airtime.station_id", 1)],
            {"unique": True, "sparse": True},
        ),
    }

    def pre_request_patch(self, request, lookup):
        # Eve turns a refusal raised from on_update into a 400, so the member
        # check also runs here, before the update, to answer 403.
        updates = request.get_json(silent=True) or {}
        blog_id = lookup.get("_id")
        if "members" not in updates or not ObjectId.is_valid(blog_id):
            return
        original = get_resource_service("blogs").find_one(
            req=None, checkUser=False, _id=ObjectId(blog_id)
        )
        if original:
            check_members_added(updates, original)

    pre_request_put = pre_request_patch


def notify_members(blog, blog_url, recipients):
    add_activity(
        "liveblog:add",
        "you have been added as a member",
        resource=None,
        item=blog,
        item_slugline=blog.get("title"),
        notify=recipients,
    )
    send_email_to_added_members(blog, recipients, blog_url)


def send_email_to_added_members(blog, recipients, blog_url):
    prefs_service = get_resource_service("preferences")
    recipients_email = []
    for user in recipients:
        # If user want to receive email notification, we add him as recipient.
        if prefs_service.email_notification_is_enabled(user_id=user):
            user_id = user if isinstance(user, ObjectId) else user["user"]
            user_doc = get_resource_service("liveblog_users").find_one(
                req=None, _id=ObjectId(user_id)
            )
            if user_doc:
                recipients_email.append(user_doc["email"])

    if recipients_email:
        title = blog["title"]
        admins = app.config["ADMINS"]
        app_name = app.config["APPLICATION_NAME"]
        subject = render_template("invited_members_subject.txt", app_name=app_name)
        text_body = render_template(
            "invited_members.txt", app_name=app_name, link=blog_url, title=title
        )
        html_body = render_template(
            "invited_members.html", app_name=app_name, link=blog_url, title=title
        )

        if not app.config.get("SUPERDESK_TESTING", False):
            send_email.delay(
                subject=subject,
                sender=admins[0],
                recipients=recipients_email,
                text_body=text_body,
                html_body=html_body,
            )


def _member_ids(members):
    return {
        str(member["user"] if isinstance(member, dict) else member)
        for member in members or []
    }


def check_members_added(blog, original=None):
    """Refuse adding members other than the owner when the plan does not
    allow managing users. Saves that keep or remove members still pass, as
    the editor's settings save always sends the whole list."""
    owner = (original or {}).get("original_creator") or blog.get("original_creator")
    added = _member_ids(blog.get("members")) - _member_ids(
        (original or {}).get("members")
    )
    added.discard(str(owner))
    if added:
        check_user_management_enabled()


class BlogService(TenantAwareService):
    notification_key = "blog"

    def on_create(self, docs):
        super().on_create(docs)
        counted = [doc for doc in docs if not is_airtime_blog(doc)]
        if counted:
            self._check_max_active(len(counted))
        for doc in docs:
            update_dates_for(doc)
            doc["original_creator"] = str(get_user().get("_id"))
            check_members_added(doc)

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

    def on_created(self, docs):
        for blog in docs:
            blog_id = str(blog["_id"])
            # Publish on s3 if possible and save the public_url in the blog.
            publish_blog_embed_on_s3.apply_async(args=[blog], countdown=2)
            # Notify client with websocket.
            push_notification(self.notification_key, created=1, blog_id=blog_id)
            # And with member emails
            members = blog.get("members", {})
            recipients = []
            for user in members:
                if isinstance(user, ObjectId):
                    recipients.append(user)
                else:
                    recipients.append(user["user"])
            self._auto_create_output(blog)
            blog_url = self._blog_url(blog["_id"])
            notify_members(blog, blog_url, recipients)

            # trigger hooks if there are any hook configured. Station blogs
            # are skipped: the hook carries the author's email, and nothing is
            # sent to the address a partner generates for its account.
            if TRIGGER_HOOK_URLS and not is_airtime_blog(blog):
                author = get_resource_service("liveblog_users").find_one(
                    req=None, _id=ObjectId(blog["original_creator"])
                )
                if author:
                    hook_data = build_hook_data(
                        events.BLOG_CREATED,
                        blog_url=blog_url,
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
        # Editor item reads only (`req` set by Eve): internal reads with
        # `req=None` must still see a switched-off station blog.
        if checkUser and req is not None:
            check_station_writable(doc)
        return doc

    def on_update(self, updates, original):
        check_station_blog_change(original, updates)
        if "members" in updates:
            check_members_added(updates, original)
        blog_status = updates.get("blog_status")
        if (
            blog_status == "open"
            and original["blog_status"] == "closed"
            and not is_airtime_blog(original)
        ):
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
            # A partner switching a station off deletes nothing; its
            # syndication ends only when the purge deletes the blog.
            if not station_writes_allowed():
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

    def replace(self, id, document, original):
        # Readonly validation does not see a field a PUT leaves out, and Eve's
        # PUT reaches the service here, not through on_replace.
        if is_airtime_blog(original):
            check_station_blog_change(original, document)
            document["airtime"] = original["airtime"]
        check_members_added(document, original)
        return super().replace(id, document, original)

    def on_updated(self, updates, original):
        original_id = str(original["_id"])
        # Invalidate cache for updated blog.
        app.blog_cache.invalidate(original_id)
        # Send notifications,
        push_notification("blogs", updated=1)
        # Notify newly added members.
        blog = original.copy()
        blog.update(updates)

        if "blog_preferences" in updates:
            # Update blog embed
            theme_name = updates["blog_preferences"].get("theme")
            if theme_name:
                publish_blog_embeds_on_s3.apply_async(
                    args=[blog], kwargs={"save": True}, countdown=2
                )

        members = updates.get("members", {})
        recipients = []
        for user in members:
            if user not in original.get("members", []):
                if isinstance(user, ObjectId):
                    recipients.append(user)
                else:
                    recipients.append(user["user"])

        url = self._blog_url(blog["_id"])
        notify_members(blog, url, recipients)

    def on_delete(self, doc):
        check_station_blog_change(doc)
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
        # Airtime owns the entitlement of its station blogs, so they do not
        # count toward the plan's blog limit.
        active = self.find({"blog_status": "open", "airtime": {"$exists": False}})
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
        # The partner service publishes after each station status change,
        # whatever the plan's features say.
        if app.config.get("SUPERDESK_TESTING") or station_writes_allowed():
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
                continue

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
