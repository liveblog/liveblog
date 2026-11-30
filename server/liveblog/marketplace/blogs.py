from superdesk.services import BaseService
from liveblog.blogs.blogs import BlogsResource
from liveblog.blogs.utils import hide_station_state
from superdesk.resource import Resource


class BlogService(BaseService):
    notification_key = "marketplace_blogs"

    def on_fetched(self, docs):
        super().on_fetched(docs)
        hide_station_state(docs["_items"])

    def on_fetched_item(self, doc):
        super().on_fetched_item(doc)
        hide_station_state([doc])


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
