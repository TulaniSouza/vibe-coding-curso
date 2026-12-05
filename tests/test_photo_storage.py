import unittest
from io import BytesIO

from PIL import Image

from photo_storage import get_photo_path, prepare_photo


class PhotoStorageTests(unittest.TestCase):
    def test_prepare_photo_accepts_supported_image_formats(self):
        for image_format, mode in (
            ("JPEG", "RGB"),
            ("PNG", "RGBA"),
            ("WEBP", "RGB"),
        ):
            with self.subTest(image_format=image_format):
                source = BytesIO()
                Image.new(mode, (4, 3), "purple").save(source, format=image_format)

                photo = prepare_photo(source.getvalue())

                self.assertEqual(photo.formato, image_format)
                with Image.open(BytesIO(photo.content)) as result:
                    self.assertEqual(result.size, (4, 3))
                    self.assertEqual(result.format, image_format)

    def test_prepare_photo_rejects_non_image_content(self):
        with self.assertRaisesRegex(ValueError, "não é uma imagem válida"):
            prepare_photo(b"not an image")

    def test_get_photo_path_rejects_paths_outside_image_directory(self):
        with self.assertRaisesRegex(ValueError, "não é válido"):
            get_photo_path("../private.txt")


if __name__ == "__main__":
    unittest.main()
