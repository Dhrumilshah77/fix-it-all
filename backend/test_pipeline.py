"""Offline checks for photo framing and pasted image links. Run: python -m unittest test_pipeline"""
import base64
import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import pipeline


def png_bytes(size, color):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


class PrepImage(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def prep(self, size):
        src = self.dir / "in.png"
        src.write_bytes(png_bytes(size, (200, 30, 30)))
        info = pipeline.prep_image(src, self.dir / "out.png", self.dir / "full.jpg")
        return info, Image.open(self.dir / "out.png").convert("RGB")

    def test_portrait_keeps_whole_photo(self):
        info, out = self.prep((366, 700))
        self.assertEqual(out.size, (pipeline.W, pipeline.H))
        self.assertTrue(info["padded"] and info["portrait"])
        # the photo spans the full height in the middle, so its top and bottom rows are kept
        self.assertEqual(out.getpixel((pipeline.W // 2, 1)), (200, 30, 30))
        self.assertEqual(out.getpixel((pipeline.W // 2, pipeline.H - 2)), (200, 30, 30))
        self.assertEqual(Image.open(self.dir / "full.jpg").size, (366, 700))

    def test_16_9_is_not_padded(self):
        info, out = self.prep((1920, 1080))
        self.assertFalse(info["padded"])
        self.assertEqual(out.size, (pipeline.W, pipeline.H))

    def test_small_photo_is_flagged(self):
        self.assertTrue(self.prep((366, 368))[0]["small"])


class PhotoLinks(unittest.TestCase):
    def test_google_images_link_is_unwrapped(self):
        url = "https://www.google.com/imgres?imgurl=https%3A%2F%2Fexample.com%2Fsink.jpg&imgrefurl=https%3A%2F%2Fexample.com"
        self.assertEqual(pipeline._unwrap(url), "https://example.com/sink.jpg")
        self.assertEqual(pipeline._unwrap("https://example.com/a.png"), "https://example.com/a.png")

    def test_data_url_is_saved(self):
        url = "data:image/png;base64," + base64.b64encode(png_bytes((10, 10), "white")).decode()
        path = pipeline.fetch_photo(url, tempfile.mkdtemp())
        self.assertEqual(Image.open(path).size, (10, 10))

    def test_data_url_that_is_not_an_image_is_refused(self):
        with self.assertRaises(ValueError):
            pipeline.fetch_photo("data:image/png;base64," + base64.b64encode(b"hello").decode(), tempfile.mkdtemp())

    def test_private_and_non_http_links_are_refused(self):
        for url in ("http://127.0.0.1:8000/x.png", "http://localhost/x.png", "http://10.0.0.5/x.png", "file:///etc/passwd"):
            with self.assertRaises(ValueError, msg=url):
                pipeline.fetch_photo(url, tempfile.mkdtemp())


if __name__ == "__main__":
    unittest.main()
