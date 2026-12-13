"""Offline checks for photo framing and pasted image links. Run: python -m unittest test_pipeline"""
import base64
import io
import tempfile
import unittest
import unittest.mock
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


class FocusCrop(unittest.TestCase):
    def test_crop_is_16_9_and_refuses_too_few_pixels(self):
        d = Path(tempfile.mkdtemp())
        Image.new("RGB", (3024, 4032), "white").save(d / "big.jpg")
        self.assertTrue(pipeline.focus_crop(d / "big.jpg", [0.33, 0.48, 0.77, 0.72], d / "out.png"))
        self.assertEqual(Image.open(d / "out.png").size, (pipeline.W, pipeline.H))
        Image.new("RGB", (800, 600), "white").save(d / "small.jpg")
        self.assertFalse(pipeline.focus_crop(d / "small.jpg", [0.4, 0.4, 0.6, 0.6], d / "out2.png"))
        self.assertFalse(pipeline.focus_crop(d / "big.jpg", [0.5, 0.5, 0.4, 0.4], d / "out3.png"))


class Replay(unittest.TestCase):
    def test_a_resaved_copy_matches_and_another_photo_does_not(self):
        d = Path(tempfile.mkdtemp())
        im = Image.new("RGB", (1200, 800), "white")
        im.paste(Image.new("RGB", (500, 300), "black"), (100, 100))
        im.save(d / "a.png")
        im.resize((600, 400)).save(d / "a_small.jpg", quality=60)
        Image.new("RGB", (1200, 800), "black").save(d / "b.png")
        self.assertTrue(pipeline.same_photo(d / "a.png", d / "a_small.jpg"))
        self.assertFalse(pipeline.same_photo(d / "a.png", d / "b.png"))

    def test_paced_adds_step_started_and_spreads_the_time(self):
        evs = [{"kind": "received", "data": {}}, {"kind": "plan", "data": {}},
               {"kind": "clip", "data": {"index": 1, "total": 1, "step": {"title": "x"}}}, {"kind": "done", "data": {}}]
        out = pipeline.paced(evs, 15)
        self.assertEqual([e["kind"] for _, e in out], ["received", "plan", "step_started", "clip", "done"])
        self.assertEqual(out[0][0], 0)
        self.assertAlmostEqual(sum(t for t, _ in out), 15)


class SavedEvents(unittest.TestCase):
    def test_saved_job_replays_like_a_live_one(self):
        jobs = Path(tempfile.mkdtemp())
        job = jobs / "abc"
        for d in ("step1", "step2", "mistake"):
            (job / d).mkdir(parents=True)
            (job / d / "output.mp4").write_bytes(b"x")
        (job / "full.mp4").write_bytes(b"x")
        plan = {"safe": True, "steps": [{"title": "A"}, {"title": "B"}],
                "mistake": {"step": 2, "title": "Rushing", "why": "It slips."}}
        (job / "plan.json").write_text(__import__("json").dumps(plan))
        (job / "savings.json").write_text('{"pro": "plumber", "saved": 100, "items": []}')
        with unittest.mock.patch.object(pipeline, "JOBS_DIR", jobs):
            ev = pipeline.saved_events("abc")
        kinds = [e["kind"] for e in ev]
        self.assertEqual(kinds, ["received", "plan", "savings", "mistake_started", "clip", "clip", "mistake", "done"])
        self.assertEqual(ev[4]["data"]["rel"], "abc/step1/output.mp4")
        self.assertEqual(ev[-1]["data"]["full_rel"], "abc/full.mp4")


if __name__ == "__main__":
    unittest.main()
