import datetime
from unittest import TestCase

import flask
from bson import ObjectId

from liveblog.blogs.utils import build_embed_code
from liveblog.partners.airtime.service import format_datetime, serialize_station

STATION_FIELDS = {
    "station_id",
    "account_id",
    "status",
    "blog_id",
    "embed_url",
    "embed_code",
    "notices",
    "delete_after",
    "created_at",
    "updated_at",
}


class FormatDatetimeTest(TestCase):
    def test_converts_aware_datetimes_to_utc(self):
        cet = datetime.timezone(datetime.timedelta(hours=1))
        value = datetime.datetime(2026, 11, 27, 13, 30, 5, 123000, tzinfo=cet)
        self.assertEqual(format_datetime(value), "2026-11-27T12:30:05Z")

    def test_takes_naive_datetimes_as_utc(self):
        value = datetime.datetime(2026, 11, 27, 13, 30, 5)
        self.assertEqual(format_datetime(value), "2026-11-27T13:30:05Z")

    def test_keeps_none(self):
        self.assertIsNone(format_datetime(None))


class SerializeStationTest(TestCase):
    def setUp(self):
        self.app = flask.Flask(__name__)
        self.app.config["CLIENT_URL"] = "https://app.liveblog.test"
        self.blog_id = ObjectId()
        self.blog = {
            "_id": self.blog_id,
            "title": "Radio Example FM",
            "public_url": "http://cdn.example/blogs/1/index.html",
            "blog_preferences": {"embed_height_responsive_default": True},
            "_created": datetime.datetime(
                2026, 11, 1, 8, 0, 0, tzinfo=datetime.timezone.utc
            ),
            "_updated": datetime.datetime(
                2026, 11, 2, 9, 15, 0, tzinfo=datetime.timezone.utc
            ),
            "airtime": {
                "station_id": "station-1",
                "account_id": "4711",
                "status": "active",
                "delete_after": None,
            },
        }

    def test_active_station(self):
        with self.app.app_context():
            station = serialize_station(self.blog)
            embed_code = build_embed_code(self.blog)

        self.assertEqual(set(station), STATION_FIELDS)
        self.assertEqual(
            station,
            {
                "station_id": "station-1",
                "account_id": "4711",
                "status": "active",
                "blog_id": str(self.blog_id),
                "embed_url": "https://cdn.example/blogs/1/index.html",
                "embed_code": embed_code,
                "notices": [],
                "delete_after": None,
                "created_at": "2026-11-01T08:00:00Z",
                "updated_at": "2026-11-02T09:15:00Z",
            },
        )
        self.assertIsNotNone(embed_code)

    def test_cancelled_station_with_notices(self):
        self.blog["airtime"].update(
            status="cancelled",
            delete_after=datetime.datetime(
                2026, 12, 27, 0, 0, 0, tzinfo=datetime.timezone.utc
            ),
        )
        notice = {
            "code": "bandwidth_warning",
            "level": "warning",
            "message": "Close to the limit",
            "created_at": "2026-11-02T09:15:00Z",
        }
        with self.app.app_context():
            station = serialize_station(self.blog, notices=[notice])

        self.assertEqual(station["status"], "cancelled")
        self.assertEqual(station["delete_after"], "2026-12-27T00:00:00Z")
        self.assertEqual(station["notices"], [notice])

    def test_unpublished_blog_has_no_embed(self):
        self.blog["public_url"] = None
        with self.app.app_context():
            station = serialize_station(self.blog)

        self.assertIsNone(station["embed_url"])
        self.assertIsNone(station["embed_code"])
