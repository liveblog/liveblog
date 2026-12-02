import inspect

import pytest

from liveblog.tests.base import TestCase
from liveblog.blogs.commands import PublishBlogsCommand, PublishBloglistCommand
from liveblog.freetypes.commands import RegisterFreetypeCommand
from liveblog.migration.migrate_tenancy import MigrateTenancyCommand
from liveblog.prepopulate.app_initialize import AppInitializeWithDataCommand
from liveblog.prepopulate.app_prepopulate import AppPrepopulateCommand
from liveblog.system_themes import system_themes
from liveblog.themes.commands import RegisterLocalThemesCommand, RegisterThemeCommand
from superdesk.commands import cli

# command name, arguments as typed on the command line, class whose run() gets them
COMMANDS = [
    (
        "app:initialize_data",
        ["-n", "roles", "-n", "config", "-p", "/tmp", "-f", "-i"],
        AppInitializeWithDataCommand,
    ),
    ("app:prepopulate", ["-f", "test.json"], AppPrepopulateCommand),
    ("register_local_themes", [], RegisterLocalThemesCommand),
    ("register_theme", ["-f", "theme.zip"], RegisterThemeCommand),
    ("register_freetype", ["--filepath", "scorecard.html"], RegisterFreetypeCommand),
    (
        "liveblog:migrate_tenancy",
        ["--dry-run", "--tenant-id", "abc", "--tenant-name", "Acme"]
        + ["--subscription-level", "solo", "--skip-elastic"],
        MigrateTenancyCommand,
    ),
    ("publish_blogs", [], PublishBlogsCommand),
    ("register_bloglist", [], PublishBloglistCommand),
]

ELASTIC_RESOURCES = ("blogs", "archive", "bandwidth")


@pytest.mark.parametrize("name,args,command_class", COMMANDS)
def test_command_options_match_run_arguments(name, args, command_class):
    command = cli.commands[name]
    params = command.make_context(name, list(args)).params
    inspect.signature(command_class().run).bind(**params)


class InitCommandsTestCase(TestCase):
    def count(self, collection, lookup=None):
        return (
            self.app.data.mongo.pymongo().db[collection].count_documents(lookup or {})
        )

    def test_liveblog_commands_are_on_the_app_cli(self):
        for name, _args, _command_class in COMMANDS:
            self.assertIn(name, self.app.cli.commands)

    async def test_initialize_data_on_empty_database(self):
        elastic = self.app.data.elastic.es
        for resource in ELASTIC_RESOURCES:
            alias = self.app.data.elastic.get_index(resource)
            for index in elastic.indices.get(index=alias):
                elastic.indices.delete(index=index)

        command = inspect.unwrap(self.app.cli.commands["app:initialize_data"].callback)
        await command(
            entity_name=(),
            path=None,
            sample_data=False,
            force=False,
            init_index_only=False,
        )

        self.assertEqual(self.count("roles"), 3)
        self.assertEqual(self.count("global_preferences"), 2)
        self.assertEqual(self.count("instance_settings"), 1)
        self.assertEqual(self.count("bandwidth"), 1)
        self.assertEqual(self.count("config"), 1)
        roles_indexes = self.app.data.mongo.pymongo().db.roles.index_information()
        self.assertTrue(roles_indexes["name_1"].get("unique"))
        for resource in ELASTIC_RESOURCES:
            index = self.app.data.elastic.get_index(resource)
            self.assertTrue(elastic.indices.exists(index=index), resource)

    def roles(self):
        roles = self.app.data.mongo.pymongo().db.roles.find()
        return {role["_id"]: role["name"] for role in roles}

    def test_initialize_data_twice_adds_nothing(self):
        AppInitializeWithDataCommand().run()
        roles = self.roles()

        AppInitializeWithDataCommand().run()

        self.assertEqual(self.roles(), roles)
        self.assertEqual(self.count("global_preferences"), 2)
        self.assertEqual(self.count("instance_settings"), 1)
        self.assertEqual(self.count("bandwidth"), 1)

    def test_register_local_themes_registers_the_system_themes(self):
        RegisterLocalThemesCommand().run()
        RegisterLocalThemesCommand().run()

        themes = list(
            self.app.data.mongo.pymongo().db.themes.find(
                {"name": {"$in": list(system_themes)}}
            )
        )
        self.assertEqual(
            sorted(theme["name"] for theme in themes), sorted(system_themes)
        )
        for theme in themes:
            self.assertIsNone(theme["tenant_id"], theme["name"])
