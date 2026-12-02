import superdesk


def init_app(app):
    # Imported here because liveblog.tenancy.service imports this package while it
    # is itself being imported, and the archive service needs liveblog.tenancy.service.
    from liveblog.archive.archive import ArchiveResource, ArchiveService

    endpoint_name = "archive"
    service = ArchiveService(endpoint_name, backend=superdesk.get_backend())
    ArchiveResource(endpoint_name, app=app, service=service)

    superdesk.privilege(
        name="archive",
        label="Archive",
        description="User can upload media.",
    )
