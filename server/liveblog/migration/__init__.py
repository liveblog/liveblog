"""One-off data migrations for instances upgrading across a release boundary.

Only needed when upgrading from 3.x; the whole package can be removed once no
supported release path starts there.
"""
from . import migrate_tenancy  # noqa: F401 (registers the CLI command)
