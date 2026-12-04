from superdesk.storage.amazon_media_storage import AmazonMediaStorage


class LiveblogAmazonMediaStorage(AmazonMediaStorage):
    """
    Core's S3 media storage, plus writes to a caller-chosen key for the files
    published under stable public paths (embeds, theme assets, blog list).
    """

    def put_to_key(self, key, content, content_type):
        """
        Not core's `put`: that one writes nothing when the key exists and replaces
        the content type with libmagic's guess, text/plain for CSS and JavaScript.
        """
        kwargs = {}
        acl = self.app.config["AMAZON_OBJECT_ACL"]
        if acl:
            kwargs["ACL"] = acl
        self.call(
            "put_object", Key=key, Body=content, ContentType=content_type, **kwargs
        )
        return key
