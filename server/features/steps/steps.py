# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license


import superdesk.tests as tests
from behave import given, when  # @UnresolvedImport
from behave.api.async_step import async_run_until_complete
from flask import json
from superdesk.tests import get_prefixed_url, set_placeholder
from superdesk.tests.steps import (
    apply_placeholders,
    assert_ok,
    if_match,
    is_user_resource,
    parse,
)
from superdesk import get_resource_service
from liveblog.tests import tenant_request_context

external_url = "http://thumbs.dreamstime.com/z/digital-nature-10485007.jpg"


@given('tenant aware "{resource}"')
@async_run_until_complete
async def given_tenant_aware_resource(context, resource):
    """Create test fixtures scoped to the current tenant context.

    Parses JSON from the step's text body, resolves placeholders, and posts
    the resulting items via the named resource service. For non-user resources
    all existing documents are deleted before insertion. For user resources
    (``users`` or ``liveblog_users``) the tenant_id is inherited from the
    currently authenticated context user so that documents are correctly
    isolated within the tenant.

    Sets ``context.data``, ``context.resource``, and an attribute named after
    the resource pointing to the last inserted item.

    Args:
        context: Behave context. ``context.text`` must contain a JSON array.
        resource: Eve resource name (e.g. ``"blogs"``, ``"liveblog_users"``).
    """
    data = apply_placeholders(context, context.text)

    # Check if this is a user resource (users or liveblog_users)
    is_user_res = is_user_resource(resource) or resource == "liveblog_users"

    async with tenant_request_context(context):
        if not is_user_res:
            get_resource_service(resource).delete_action()

        items = [parse(item, resource) for item in json.loads(data)]

        if is_user_res:
            for item in items:
                item.setdefault("needs_activation", False)
                # Ensure users inherit tenant from test user
                if (
                    hasattr(context, "user")
                    and context.user
                    and "tenant_id" in context.user
                ):
                    item["tenant_id"] = context.user["tenant_id"]
            # Core's users service hashes the password in its async create hook,
            # which the sync `post` does not run.
            await get_resource_service(resource).post_async(items)
        else:
            get_resource_service(resource).post(items)
        context.data = items
        context.resource = resource
        try:
            setattr(context, resource, items[-1])
        except KeyError:
            pass


@given('tenant aware "{resource}" as item list')
@async_run_until_complete
async def given_tenant_aware_resource_as_item_list(context, resource):
    """Like 'tenant aware' but stores each item as resource[0], resource[1], etc."""
    data = apply_placeholders(context, context.text)

    async with tenant_request_context(context):
        if not is_user_resource(resource):
            get_resource_service(resource).delete_action()

        items = [parse(item, resource) for item in json.loads(data)]
        get_resource_service(resource).post(items)
        context.data = items
        context.resource = resource
        for i, item in enumerate(items):
            setattr(context, "{}[{}]".format(resource, i), item)


@given('empty tenant aware "{resource}"')
@async_run_until_complete
async def given_empty_tenant_aware_resource(context, resource):
    """Delete all test fixtures with proper tenant context for tenant-aware services."""
    if not is_user_resource(resource):
        async with tenant_request_context(context):
            get_resource_service(resource).delete_action()


@when("we switch to user of type user")
@async_run_until_complete
async def when_we_switch_user_of_type_user(context):
    user = {
        "username": "test-user-2",
        # Core creates this user through its users model, which requires an
        # email and a password of at least 5 characters.
        "email": "test-user-2@example.com",
        "password": "password",
        "is_active": True,
        "needs_activation": False,
        "user_type": "user",
    }
    # Set tenant_id from context if available
    if hasattr(context, "user") and context.user and "tenant_id" in context.user:
        user["tenant_id"] = context.user["tenant_id"]

    await tests.setup_auth_user(context, user)
    set_placeholder(context, "USERS_ID", str(context.user["_id"]))


async def patch_test_user(context, updates):
    url = get_prefixed_url(context.app, "/liveblog_users/%s" % context.user["_id"])
    response = await context.client.get(url, headers=context.headers)
    assert response.status_code == 200, await response.get_data()
    etag = json.loads(await response.get_data())["_etag"]
    response = await context.client.patch(
        url, data=json.dumps(updates), headers=if_match(context, etag)
    )
    await assert_ok(response)


@given('the test user has "{role_name}" role')
@async_run_until_complete
async def given_test_user_has_role(context, role_name):
    async with tenant_request_context(context):
        role = get_resource_service("roles").find_one(req=None, name=role_name)
    await patch_test_user(context, {"role": str(role["_id"])})


@given('the test user has "{user_type}" as user type')
@async_run_until_complete
async def given_test_user_has_user_type(context, user_type):
    await patch_test_user(context, {"user_type": user_type})


async def login_as(context, username, password):
    """Login as a user, preserving their tenant_id if they were created in the same tenant."""
    user = {
        "username": username,
        "password": password,
        "is_active": True,
        "is_enabled": True,
        "needs_activation": False,
    }

    if context.text:
        user.update(json.loads(context.text))

    # If logging in as a user created in this test, get their tenant_id from the database
    async with context.app.test_request_context(context.app.config["URL_PREFIX"]):
        # Check system users service (no tenant filtering, username is globally unique)
        users_service = get_resource_service("users")
        existing_user = users_service.find_one(req=None, username=username)

        if existing_user and "tenant_id" in existing_user:
            user["tenant_id"] = existing_user["tenant_id"]
        elif hasattr(context, "user") and context.user and "tenant_id" in context.user:
            # If user doesn't exist but there's a tenant context, inherit it
            # This allows temporary test users to work within tenant-aware tests
            user["tenant_id"] = context.user["tenant_id"]

    await tests.setup_auth_user(context, user)


@given('we login as user "{username}" with password "{password}"')
@async_run_until_complete
async def given_we_login_as_user(context, username, password):
    await login_as(context, username, password)


@when('we login as user "{username}" with password "{password}"')
@async_run_until_complete
async def when_we_login_as_user(context, username, password):
    await login_as(context, username, password)


@when('we register "{theme_name}"')
@async_run_until_complete
async def step_impl_register_themes(context, theme_name):
    async with context.app.test_request_context(context.app.config["URL_PREFIX"]):
        theme = get_resource_service("themes").find_one(req=None, name=theme_name)
        return get_resource_service("themes").save_or_update_theme(theme)
