import click
from superdesk import get_resource_service
from superdesk.commands import cli
from .themes import register_a_theme


def _print_result_to_stdout(created, updated):
    print("%d themes registered" % (len(created) + len(updated)))
    if created:
        print("added:")
        for theme in created:
            print(
                "\t+ %s %s (%s)"
                % (theme.get("label", theme["name"]), theme["version"], theme["name"])
            )
    if updated:
        print("updated:")
        for theme in updated:
            print(
                "\t* %s %s (%s)"
                % (theme.get("label", theme["name"]), theme["version"], theme["name"])
            )


@cli.command("register_local_themes")
def register_local_themes_command():
    """Register the themes bundled with Liveblog, updating the registered ones."""
    RegisterLocalThemesCommand().run()


@cli.command("register_theme")
@click.option("--filepath", "-f", "filepath", required=True)
def register_theme_command(filepath):
    """Register the theme packaged in the given zip file."""
    RegisterThemeCommand().run(filepath)


class RegisterLocalThemesCommand:
    def run(self):
        theme_service = get_resource_service("themes")
        created, updated = theme_service.update_registered_theme_with_local_files(
            force=True
        )
        _print_result_to_stdout(created, updated)


class RegisterThemeCommand:
    """
    Class defining the register of a theme command.
    """

    def run(self, filepath):
        result, theme_json = register_a_theme(filepath)
        results = {"created": [], "updated": [], "unchanged": []}
        results[result.get("status")].append(result.get("theme"))
        _print_result_to_stdout(results.get("created"), results.get("updated"))
