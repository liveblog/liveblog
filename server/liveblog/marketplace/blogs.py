from superdesk.services import BaseService
from liveblog.blogs.blogs import BlogsResource
from liveblog.blogs.utils import HideStationStateMixin
from superdesk.resource import Resource


class BlogService(HideStationStateMixin, BaseService):
    notification_key = "marketplace_blogs"


# Outgoing endpoint used by the central marketplace app
class BlogResource(Resource):
    url = "marketed/blogs"
    datasource = {
        "source": "blogs",
        "search_backend": None,
        "default_sort": [("_updated", -1)],
        "elastic_filter": {
            "bool": {
                "must": [
                    {"term": {"market_enabled": "true"}},
                    {"term": {"blog_status": "open"}},
                ]
            }
        },
        # projection don't work
        "projection": {"blog_preferences": 0, "airtime": 0},
    }
    public_methods = ["GET"]

    schema = {}
    schema.update(BlogsResource.schema)
