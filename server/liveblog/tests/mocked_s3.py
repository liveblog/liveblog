from aiomoto import mock_aws

from liveblog.blogs.storage import LiveblogAmazonMediaStorage

BUCKET = "liveblog-test-bucket"
MEDIA_PREFIX = "https://cdn.example.com/media"


class MockedS3Mixin:
    """Call `use_mocked_s3` after `super().asyncSetUp()`, which resets the config."""

    def use_mocked_s3(self):
        mock = mock_aws()
        mock.__enter__()
        self.addCleanup(mock.__exit__, None, None, None)

        self.app.config.update(
            {
                "AMAZON_CONTAINER_NAME": BUCKET,
                "AMAZON_ACCESS_KEY_ID": "testing",
                "AMAZON_SECRET_ACCESS_KEY": "testing",
                "AMAZON_REGION": "us-east-1",
                "AMAZON_ENDPOINT_URL": "",
                "AMAZON_S3_SUBFOLDER": "",
                "MEDIA_PREFIX": MEDIA_PREFIX,
            }
        )
        storage = LiveblogAmazonMediaStorage(self.app)
        storage.client.create_bucket(Bucket=BUCKET)

        previous = self.app.media
        self.app.media = storage
        self.addCleanup(setattr, self.app, "media", previous)

        async def close_async_client():
            if storage.client_async:
                await storage.client_async.__aexit__(None, None, None)

        self.addAsyncCleanup(close_async_client)
        return storage

    def s3_keys(self):
        listing = self.app.media.client.list_objects_v2(Bucket=BUCKET)
        return sorted(obj["Key"] for obj in listing.get("Contents", []))

    def s3_object(self, key):
        """The stored body as text and its content type."""
        obj = self.app.media.client.get_object(Bucket=BUCKET, Key=key)
        return obj["Body"].read().decode("utf-8"), obj["ContentType"]
