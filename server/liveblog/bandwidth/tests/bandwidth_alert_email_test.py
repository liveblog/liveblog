from unittest.mock import patch

from superdesk import get_resource_service

from liveblog.tests.base import TestCase

GB = 1024**3


class BandwidthAlertEmailTestCase(TestCase):
    def send_alert(self, used_bytes):
        with patch.object(
            self.app.features, "get_feature_limit", return_value=1
        ), self.app.mail.record_messages() as outbox:
            get_resource_service("bandwidth").send_email_if_bandwidth_exceeded(
                used_bytes
            )
        return outbox

    def test_sends_the_alert_from_sync_code(self):
        outbox = self.send_alert(0.8 * GB)

        self.assertEqual(len(outbox), 1)
        self.assertIn("80.0", outbox[0].body)

    async def test_sends_the_alert_inside_a_running_loop(self):
        outbox = self.send_alert(0.8 * GB)

        self.assertEqual(len(outbox), 1)

    def test_sends_nothing_below_the_threshold(self):
        self.assertEqual(self.send_alert(0.5 * GB), [])
