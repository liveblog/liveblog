"""Core's `superdesk.upload`, except that the raw media route needs no credentials:
media URLs end up in `<img>` tags, which send no Authorization header."""
import superdesk
from quart_babel import gettext
from superdesk.core import get_current_app
from superdesk.errors import SuperdeskApiError
from superdesk.flask import Blueprint, make_response, request
from superdesk.storage.superdesk_file import (
    generate_response_for_file,
    get_file_request_range,
)
from superdesk.upload import UploadResource, UploadService, upload_url

bp = Blueprint("upload_raw", __name__)


@bp.route("/upload-raw/<path:media_id>", methods=["GET", "OPTIONS", "HEAD"])
async def get_upload_as_data_uri(media_id):
    app = get_current_app()

    if request.method == "OPTIONS":
        response = await make_response()
        response.headers.add("Access-Control-Allow-Origin", "*")
        response.headers.add("Access-Control-Allow-Headers", "*")
        response.headers.add("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        return response

    begin, end = get_file_request_range(request.range)
    if not request.args.get("resource"):
        media_file = await app.media.get_by_filename_async(
            media_id, begin=begin, end=end
        )
    else:
        media_file = await app.media.get_async(
            media_id, request.args["resource"], begin=begin, end=end
        )
    if media_file:
        return await generate_response_for_file(media_file)

    raise SuperdeskApiError.notFoundError(gettext("File not found on media storage."))


def init_app(app) -> None:
    endpoint_name = "upload"
    service = UploadService(endpoint_name, backend=superdesk.get_backend())
    UploadResource(endpoint_name, app=app, service=service)
    superdesk.blueprint(bp, app)
    app.upload_url = upload_url

    # Any logged in user can upload, for example their own avatar.
    superdesk.intrinsic_privilege(resource_name="upload", method=["POST"])
