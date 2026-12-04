# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

import os
import json
import click
import flask
import superdesk
import werkzeug.exceptions

from eve.utils import date_to_str
from bson.objectid import ObjectId
from flask import current_app as app

from superdesk.utc import utcnow
from superdesk import get_resource_service
from superdesk.commands import cli
from superdesk.core import get_current_app
from superdesk.db import clean_dbs
from superdesk.resource import Resource
from superdesk.services import BaseService

from liveblog.tenancy.context import system_context
from settings import SUBSCRIPTION_LEVEL_NETWORK


def apply_placeholders(placeholders, text):
    if not placeholders or not text:
        return text
    for tag, value in placeholders.items():
        text = text.replace(tag, value)
    return text


async def set_logged_user(username, password):
    auth_token = get_resource_service("auth").find_one(username=username, req=None)
    if not auth_token:
        user = {"username": username, "password": password}
        await get_resource_service("auth_db").post_async([user])
        auth_token = get_resource_service("auth").find_one(username=username, req=None)
    flask.g.user = get_resource_service("users").find_one(req=None, username=username)
    flask.g.auth = auth_token


def get_default_user():
    user = {
        "username": "test_user",
        "password": "test_password",
        "is_active": True,
        "needs_activation": False,
        "first_name": "first name",
        "last_name": "last name",
        "email": "test_user@test.com",
    }
    return user


async def _register_default_user(default_user):
    """Register the default user via RegistrationService, creating a tenant automatically.

    Prepopulate profiles seed multiple blogs/themes/posts, so the generated tenant
    must keep a high-enough entitlement level for fixture loading to succeed.

    Returns the tenant_id so it can be used as a placeholder in prepopulate data.
    """
    from liveblog.tenancy.registration import RegistrationService

    users_service = get_resource_service("users")
    tenants_service = get_resource_service("tenants")
    user = users_service.find_one(req=None, username=default_user["username"])
    if user:
        tenant_id = user.get("tenant_id")
        if tenant_id:
            tenants_service.patch(
                tenant_id, {"subscription_level": SUBSCRIPTION_LEVEL_NETWORK}
            )
        return str(user.get("tenant_id", ""))

    reg = RegistrationService()
    result = await reg.register_new_user_async(dict(default_user))
    tenants_service.patch(
        result["tenant_id"], {"subscription_level": SUBSCRIPTION_LEVEL_NETWORK}
    )
    return str(result["tenant_id"])


async def prepopulate_data(file_name, default_user=get_default_user(), tenant_id=None):
    placeholders = {"NOW()": date_to_str(utcnow())}
    if tenant_id:
        placeholders["-id default-tenant-"] = tenant_id
    users = {default_user["username"]: default_user["password"]}
    default_username = default_user["username"]
    file = os.path.join(os.path.abspath(os.path.dirname(__file__)), file_name)
    with open(file, "rt", encoding="utf8") as app_prepopulation:
        json_data = json.load(app_prepopulation)
        for item in json_data:
            resource = item.get("resource", None)
            service = get_resource_service(resource)
            username = item.get("username", None) or default_username
            await set_logged_user(username, users[username])
            id_name = item.get("id_name", None)
            id_update = item.get("id_update", None)
            text = json.dumps(item.get("data", None))
            text = apply_placeholders(placeholders, text)
            data = json.loads(text)
            if resource:
                app.data.mongo._mongotize(data, resource)
            if resource == "users":
                users.update({data["username"]: data["password"]})
            if id_update:
                id_update = apply_placeholders(placeholders, id_update)
                if hasattr(service, "patch_async"):
                    res = await service.patch_async(ObjectId(id_update), data)
                else:
                    res = service.patch(ObjectId(id_update), data)
                if not res:
                    raise Exception()
            else:
                try:
                    if hasattr(service, "post_async"):
                        ids = await service.post_async([data])
                    else:
                        ids = service.post([data])
                except werkzeug.exceptions.Conflict:
                    ids = [data["_id"]]  # data with given id is there already
                except superdesk.errors.SuperdeskApiError:
                    continue  # an error raised by validation - can't guess why, so ignore
                if not ids:
                    raise Exception()
                if id_name:
                    placeholders[id_name] = str(ids[0])


prepopulate_schema = {
    "profile": {"type": "string", "required": False, "default": "app_prepopulate_data"},
    "remove_first": {"type": "boolean", "required": False, "default": True},
}


class PrepopulateResource(Resource):
    """Prepopulate application data."""

    schema = prepopulate_schema
    resource_methods = ["POST"]
    public_methods = ["POST"]


class PrepopulateService(BaseService):
    async def create_async(self, docs, **kwargs):
        # The config can leave testing mode after `init_app` registered the endpoint.
        if not app.config.get("SUPERDESK_TESTING"):
            flask.abort(404)

        for doc in docs:
            if doc.get("remove_first"):
                await clean_dbs(superdesk.app, force=True)

            default_user = get_default_user()
            tenant_id = await _register_default_user(default_user)
            await prepopulate_data(
                doc.get("profile") + ".json", default_user, tenant_id=tenant_id
            )
        return ["OK"]


@cli.command("app:prepopulate")
@click.option("--file", "-f", "prepopulate_file", default="app_prepopulate_data.json")
async def app_prepopulate_command(prepopulate_file):
    """Load the given prepopulate profile; its tenant placeholders become the default user's tenant."""
    return await AppPrepopulateCommand().run(prepopulate_file)


class AppPrepopulateCommand:
    async def run(self, prepopulate_file):
        app = get_current_app().as_any()
        # The login reads the request. The system context keeps documents that have
        # no tenant in the profile, such as themes, without one.
        async with app.test_request_context("/prepopulate", method="POST"):
            with system_context():
                default_user = get_default_user()
                tenant_id = await _register_default_user(default_user)
                await prepopulate_data(
                    prepopulate_file, default_user, tenant_id=tenant_id
                )
