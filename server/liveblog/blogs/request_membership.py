# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license


import logging

from bson.objectid import ObjectId
from flask import current_app as app
from flask import g
from liveblog.common import RequestPathLinksMixin, get_user
from superdesk import get_resource_service
from superdesk.activity import add_activity
from superdesk.emails import send_email
from superdesk.flask import render_template
from superdesk.preferences import get_user_notification_preferences
from superdesk.errors import SuperdeskApiError
from superdesk.notification import push_notification
from superdesk.resource import Resource
from superdesk.services import BaseService

logger = logging.getLogger("superdesk")


async def notify_the_owner(doc, origin):
    if not get_user():
        logger.info("there is no logged in user so no membership is allowed")
    else:
        blog = get_resource_service("blogs").find_one(req=None, _id=doc.get("blog"))
        owner = blog.get("original_creator")
        await add_activity(
            "liveblog:request",
            "one user requested liveblog membership",
            resource=None,
            item=blog,
            item_slugline=blog.get("title"),
            notify=[owner],
        )
        await send_email_to_owner(doc, owner, origin)


async def send_email_to_owner(doc, owner, origin):
    blog = get_resource_service("blogs").find_one(req=None, _id=doc.get("blog"))
    user_doc = get_resource_service("liveblog_users").find_one(req=None, _id=owner)

    if user_doc and get_user_notification_preferences(user_doc)["email"]:
        recipients = [user_doc["email"]]
        username = g.user.get("display_name") or g.user.get("username")
        url = "{}/#/liveblog/settings/{}".format(origin, doc["_id"])
        await _send_request_email(blog["title"], url, username, recipients)


async def _send_request_email(title, url, username, recipients):
    app_name = app.config["APPLICATION_NAME"]
    subject = await render_template("owner_email_subject.txt", app_name=app_name)
    text_body = await render_template(
        "owner_request.txt",
        app_name=app_name,
        link=url,
        name_of_user=username,
        title=title,
    )
    html_body = await render_template(
        "owner_request.html",
        app_name=app_name,
        link=url,
        name_of_user=username,
        title=title,
    )
    await send_email.delay(
        subject=subject,
        sender=app.config["ADMINS"][0],
        recipients=recipients,
        text_body=text_body,
        html_body=html_body,
    )


request_schema = {
    "blog": Resource.rel("blogs", True),
    "original_creator": Resource.rel("users", True),
    "message": {"type": "string"},
}


class MembershipResource(Resource):
    schema = request_schema
    datasource = {"source": "request_membership", "default_sort": [("_updated", -1)]}
    resource_methods = ["POST"]
    item_methods = ["GET", "DELETE"]
    privileges = {"POST": "request_membership", "DELETE": "request_membership"}


class MembershipService(BaseService):
    """Handles creation and deletion of blog membership requests.

    Tenant isolation is achieved through blog-scoped validation rather than
    TenantAwareService inheritance. Since every request references a blog
    (required field), and BlogService is tenant-aware, validating the blog
    implicitly scopes all operations to the current tenant. Bare listing
    is disabled on MembershipResource (resource_methods = ["POST"]).
    """

    notification_key = "request"

    def _validate_blog_access(self, blog_id):
        blog = get_resource_service("blogs").find_one(req=None, _id=blog_id)
        if not blog:
            raise SuperdeskApiError.notFoundError(message="Blog not found")
        return blog

    def on_create(self, docs):
        for doc in docs:
            self._validate_blog_access(doc["blog"])
            doc["original_creator"] = get_user().get("_id")

            if self.find_one(
                req=None, blog=doc["blog"], original_creator=get_user().get("_id")
            ):
                raise SuperdeskApiError.badRequestError(
                    message="A request has already been sent"
                )
        super().on_create(docs)

    async def on_created_async(self, docs):
        # Core's activity log is async, so the owner is notified only for writes
        # through the async service path, which the REST API uses.
        for doc in docs:
            # Already stored: a failed notification must not stop the rest of the write.
            try:
                await notify_the_owner(doc, app.config["CLIENT_URL"])
            except Exception:
                logger.exception(
                    'Could not notify the owner of blog "{}"'.format(doc.get("blog"))
                )

    def on_created(self, docs):
        for doc in docs:
            push_notification(
                self.notification_key, created=1, request_id=str(doc.get("_id"))
            )


class MemberListResource(Resource):
    url = 'blogs/<regex("[a-f0-9]{24}"):blog_id>/request_membership'
    schema = request_schema
    datasource = {"source": "request_membership"}
    resource_methods = ["GET"]


class MemberListService(RequestPathLinksMixin, BaseService):
    """Lists pending membership requests for a specific blog.

    Tenant isolation: validates the blog_id from the URL belongs to the
    current user's tenant via BlogService.find_one() (tenant-filtered)
    before querying the request_membership collection.
    """

    def get(self, req, lookup):
        if lookup.get("blog_id"):
            blog_id = ObjectId(lookup["blog_id"])
            blog = get_resource_service("blogs").find_one(req=None, _id=blog_id)
            if not blog:
                raise SuperdeskApiError.notFoundError(message="Blog not found")
            lookup["blog"] = blog_id
            del lookup["blog_id"]
        return super().get(req, lookup)
