from unittest import TestCase

import flask

from liveblog.billing.endpoints import billing_blueprint


class BillingConfigEndpointTest(TestCase):
    """GET /api/billing/config is public and tells the client whether sign-up is offered."""

    def get_config(self, **config):
        app = flask.Flask(__name__)
        app.config.update(config)
        app.register_blueprint(billing_blueprint)

        response = app.test_client().get("/api/billing/config")

        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def test_registration_enabled_follows_the_setting(self):
        for billing_required in (True, False):
            for enabled in (True, False):
                body = self.get_config(
                    STRIPE_BILLING_REQUIRED=billing_required,
                    REGISTRATION_ENABLED=enabled,
                )

                self.assertIs(body["registration_enabled"], enabled)
                self.assertIs(body["billing_required"], billing_required)

    def test_registration_is_reported_off_without_the_setting(self):
        for billing_required in (True, False):
            body = self.get_config(STRIPE_BILLING_REQUIRED=billing_required)

            self.assertIs(body["registration_enabled"], False)
