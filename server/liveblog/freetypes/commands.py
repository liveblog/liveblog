import ntpath
import click
from superdesk import get_resource_service
from superdesk.commands import cli


@cli.command("register_freetype")
@click.option("--filepath", "-f", "filepath", required=True)
def register_freetype_command(filepath):
    """Register the freetype template in the given file, named after the file."""
    RegisterFreetypeCommand().run(filepath)


class RegisterFreetypeCommand:
    """
    Class defining the register of a freetype command.
    """

    def run(self, filepath):
        freetype_handler = open(filepath, "r")
        freetype_template = freetype_handler.read()
        freetype_handler.close()
        freetype_name = ntpath.splitext(ntpath.basename(filepath))[0]
        freetype_service = get_resource_service("freetypes")
        freetype_service.register_freetype_files(freetype_template, freetype_name)
