#!/usr/bin/env python3

"""Liveblog Manager"""

from app import get_app
import flask_s3
from quart.cli import QuartGroup, pass_script_info

cli = QuartGroup(create_app=get_app)


@cli.command("publish")
@pass_script_info
def publish(info):
    """Upload the static assets to Amazon S3."""
    flask_s3.create_all(info.load_app())


if __name__ == "__main__":
    cli.main()

# EOF
