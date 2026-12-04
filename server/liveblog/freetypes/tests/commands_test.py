import os
import shutil
import tempfile

from superdesk import get_resource_service
from superdesk.tests import TestCase

from liveblog import freetypes, tenants
from liveblog.common import run_once
from liveblog.freetypes.commands import RegisterFreetypeCommand


class RegisterFreetypeCommandTestCase(TestCase):
    @run_once
    def setup_test_case(self):
        self.app.config.update({"LIVEBLOG_DEBUG": True, "DEBUG": False})
        for lb_app in [tenants, freetypes]:
            lb_app.init_app(self.app)

    def setUp(self):
        super().setUp()
        self.setup_test_case()
        self.db = self.app.data.mongo.pymongo().db
        self.command = RegisterFreetypeCommand()
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir)

    def add_tenant(self, name):
        return get_resource_service("tenants").post(
            [{"name": name, "subscription_level": "team", "settings": {}}]
        )[0]

    def register(self, template, tenant_id=None):
        path = os.path.join(self.tmpdir, "quote.html")
        with open(path, "w") as handler:
            handler.write(template)
        self.command.run(path, tenant_id=tenant_id)

    def stored(self):
        return list(self.db.freetypes.find({"name": "quote"}).sort("_id", 1))

    def test_single_tenant_create_and_reregister_keep_the_tenant(self):
        tenant_id = self.add_tenant("Only")

        self.register("<p>v1</p>")
        [created] = self.stored()
        self.assertEqual(created["tenant_id"], tenant_id)

        self.register("<p>v2</p>")
        [replaced] = self.stored()
        self.assertEqual(replaced["_id"], created["_id"])
        self.assertEqual(replaced["template"], "<p>v2</p>")
        self.assertEqual(replaced["tenant_id"], tenant_id)

    def test_several_tenants_without_tenant_id_refuses(self):
        self.add_tenant("First")
        second_id = self.add_tenant("Second")
        self.register("<p>second</p>", tenant_id=str(second_id))

        with self.assertRaises(SystemExit) as raised:
            self.register("<p>changed</p>")
        self.assertIn("pass --tenant-id", str(raised.exception))

        [untouched] = self.stored()
        self.assertEqual(untouched["template"], "<p>second</p>")
        self.assertEqual(untouched["tenant_id"], second_id)

    def test_tenant_id_never_touches_another_tenants_freetype(self):
        first_id = self.add_tenant("First")
        second_id = self.add_tenant("Second")
        self.register("<p>second</p>", tenant_id=str(second_id))

        self.register("<p>first v1</p>", tenant_id=str(first_id))
        self.register("<p>first v2</p>", tenant_id=str(first_id))

        second, first = self.stored()
        self.assertEqual(second["tenant_id"], second_id)
        self.assertEqual(second["template"], "<p>second</p>")
        self.assertEqual(first["tenant_id"], first_id)
        self.assertEqual(first["template"], "<p>first v2</p>")

    def test_no_tenant_registers_without_one(self):
        self.register("<p>v1</p>")
        [created] = self.stored()
        self.assertIsNone(created.get("tenant_id"))
