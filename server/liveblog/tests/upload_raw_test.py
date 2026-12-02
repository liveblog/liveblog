from io import BytesIO

from liveblog.tests.base import TestCase

CONTENT = b"raw media bytes"


class UploadRawTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()

    async def test_stored_media_is_served_without_credentials(self):
        async with self.app.app_context():
            media_id = await self.app.media.put_async(
                BytesIO(CONTENT), filename="picture.jpg", content_type="image/jpeg"
            )
            response = await self.client.get("/api/upload-raw/{}.jpg".format(media_id))
            body = await response.get_data()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(body, CONTENT)
        self.assertEqual(response.mimetype, "image/jpeg")

    async def test_unknown_media_is_not_found(self):
        async with self.app.app_context():
            response = await self.client.get(
                "/api/upload-raw/5ad052984d003d28097d794a.jpg"
            )

        self.assertEqual(response.status_code, 404)

    async def test_uploading_requires_credentials(self):
        async with self.app.app_context():
            response = await self.client.post("/api/upload", form={"URL": "x"})

        self.assertEqual(response.status_code, 401)
