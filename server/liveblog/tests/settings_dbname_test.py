import importlib
import os
import unittest
from unittest.mock import patch

import settings

PREFIXES = ("MONGO", "LEGAL_ARCHIVE", "ARCHIVED", "CONTENTAPI_MONGO")


class DatabaseNameSettingsTestCase(unittest.TestCase):
    def load_settings(self, env):
        clean = {
            key: value
            for key, value in os.environ.items()
            if not key.endswith(("_URI", "_DBNAME"))
        }
        with patch.dict(os.environ, {**clean, **env}, clear=True):
            loaded = importlib.reload(settings)
            names = {prefix: getattr(loaded, prefix + "_DBNAME") for prefix in PREFIXES}
        self.addCleanup(importlib.reload, settings)
        return names

    def test_names_follow_the_uris(self):
        names = self.load_settings(
            {
                prefix + "_URI": "mongodb://db.example:27017/own_" + prefix.lower()
                for prefix in PREFIXES
            }
        )

        self.assertEqual(
            names, {prefix: "own_" + prefix.lower() for prefix in PREFIXES}
        )

    def test_an_explicit_name_wins(self):
        names = self.load_settings(
            {"MONGO_URI": "mongodb://db.example/own", "MONGO_DBNAME": "explicit"}
        )

        self.assertEqual(names["MONGO"], "explicit")

    def test_defaults_without_uris(self):
        self.assertEqual(
            self.load_settings({}),
            {
                "MONGO": "liveblog",
                "LEGAL_ARCHIVE": "legal_archive",
                "ARCHIVED": "archived",
                "CONTENTAPI_MONGO": "contentapi",
            },
        )
