import re
from io import BytesIO

from PIL import Image
from superdesk import get_resource_service
from werkzeug.datastructures import FileStorage

from liveblog.tests.mocked_s3 import MEDIA_PREFIX, MockedS3Mixin
from liveblog.tests.tenant_test_case import TenantAwareTestCase


def png_bytes():
    buffer = BytesIO()
    Image.new("RGB", (40, 30), "red").save(buffer, "PNG")
    return buffer.getvalue()


class ArchiveMediaStorageTestCase(MockedS3Mixin, TenantAwareTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.setup_tenant_and_user()

    def upload_picture(self, content):
        media = FileStorage(
            BytesIO(content), filename="pic.png", content_type="image/png"
        )
        doc_id = get_resource_service("archive").post([{"media": media}])[0]
        return self.app.data.mongo.find_one_raw("archive", _id=doc_id)

    async def served(self, media_id):
        media = await self.app.media.get_by_filename_async(str(media_id))
        async with media:
            return await media.to_bytes()

    async def test_picture_on_gridfs(self):
        content = png_bytes()

        doc = self.upload_picture(content)

        self.assertEqual(doc["type"], "picture")
        self.assertEqual(await self.served(doc["media"]), content)
        self.assertIn("thumbnail", doc["renditions"])
        for rendition in doc["renditions"].values():
            self.assertTrue(self.app.media.exists(rendition["media"]))

    async def test_picture_on_s3(self):
        self.use_mocked_s3()
        content = png_bytes()

        doc = self.upload_picture(content)

        # Core's media ids: a time folder and a new ObjectId.
        self.assertRegex(doc["media"], r"^\d{10}/[0-9a-f]{24}$")
        self.assertEqual(await self.served(doc["media"]), content)
        keys = self.s3_keys()
        self.assertIn(doc["media"], keys)
        self.assertIn("thumbnail", doc["renditions"])
        for rendition in doc["renditions"].values():
            self.assertIn(rendition["media"], keys)
            self.assertEqual(rendition["href"], f"{MEDIA_PREFIX}/{rendition['media']}")
        self.assertTrue(all(re.match(r"^\d{10}/", key) for key in keys), keys)
