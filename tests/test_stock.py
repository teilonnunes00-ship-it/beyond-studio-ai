import unittest
from unittest.mock import patch
from backend.app import stock

class FakeResp:
    def __init__(self, payload): self._p = payload
    def raise_for_status(self): pass
    def json(self): return self._p

class FakeClient:
    def get(self, url, params=None, timeout=None, headers=None):
        if "images-api.nasa.gov" in url and params["media_type"] == "video":
            return FakeResp({"collection": {"items": [{
                "href": "https://images-assets.nasa.gov/video/X/collection.json",
                "data": [{"title": "Nebula", "nasa_id": "X", "center": "GSFC"}],
                "links": [{"href": "https://images-assets.nasa.gov/video/X/thumb.jpg"}]}]}})
        if url.endswith("collection.json"):
            return FakeResp(["http://images-assets.nasa.gov/video/X/X~preview.mp4",
                             "http://images-assets.nasa.gov/video/X/X~orig.mp4"])
        if "advancedsearch" in url:
            return FakeResp({"response": {"docs": [
                {"identifier": "ok", "title": "Ocean", "licenseurl":
                 "https://creativecommons.org/licenses/by/4.0/", "creator": "Ana"},
                {"identifier": "nc", "title": "Nope", "licenseurl":
                 "https://creativecommons.org/licenses/by-nc/4.0/"},
                {"identifier": "sem", "title": "Sem licença"}]}})
        if "metadata/ok" in url:
            return FakeResp({"files": [{"name": "ocean.mp4", "size": "1000",
                                        "length": "12.5"}]})
        raise AssertionError(url)

class TestStockNewSources(unittest.TestCase):
    def test_nasa_video_prefere_orig_mp4(self):
        with patch.object(stock, "_client", FakeClient()):
            out = stock._nasa("nebula", 4, "video")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["url"].endswith("X~orig.mp4"))
        self.assertIn("NASA", out[0]["license"])

    def test_archive_so_licenca_comercial(self):
        with patch.object(stock, "_client", FakeClient()):
            out = stock._archive("ocean", 4, "video")
        self.assertEqual([o["title"] for o in out], ["Ocean"])
        self.assertEqual(out[0]["duration"], 12.5)

    def test_license_ok(self):
        self.assertTrue(stock._archive_license_ok(
            "https://creativecommons.org/publicdomain/zero/1.0/"))
        self.assertFalse(stock._archive_license_ok(
            "https://creativecommons.org/licenses/by-nc-nd/4.0/"))
        self.assertFalse(stock._archive_license_ok(""))

    def test_search_intercala_e_dedup(self):
        a = [{"url": "https://x/1.mp4", "source": "A", "width": 640},
             {"url": "https://x/2.mp4", "source": "A", "width": 640}]
        b = [{"url": "https://x/1.mp4", "source": "B", "width": 640},
             {"url": "https://x/3.webm", "source": "B", "width": 1920}]
        with patch.object(stock, "_wikimedia", return_value=a), \
             patch.object(stock, "_nasa", return_value=b), \
             patch.object(stock, "_archive", return_value=[]), \
             patch.object(stock, "_pexels", return_value=[]), \
             patch.object(stock, "_pixabay", return_value=[]), \
             patch.object(stock, "_mixkit", return_value=[]):
            r = stock.search("video", "q", limit=8)
        urls = [x["url"] for x in r["results"]]
        self.assertEqual(urls.count("https://x/1.mp4"), 1)
        self.assertEqual(urls[-1], "https://x/3.webm")  # mp4 primeiro

FREE_HTML = """<html><head><title>Shapes in space of a supernova - Free Stock Video</title></head>
<body><video src="https://assets.mixkit.co/videos/10418/10418-720.mp4"></video>
<img src="https://assets.mixkit.co/videos/10418/10418-thumb-360-0.jpg">
<p>Free Download Download this free stock video clip for commercial or personal use,
under the Mixkit Stock Video Free License.</p>
<p>HD Ready 720x1080, Full HD 1080x1920, Attributes, Duration, 0:11, Frame Rate, 24 fps</p>
</body></html>"""
RESTRICTED_HTML = """<html><head><title>Above desert hills - Free Stock Video</title></head>
<body><p>Free Download - 720p Version for Personal Use only Download this free
stock video clip for personal use only, under the Mixkit Restricted License.</p>
<p>1280x720 Duration 0:20</p></body></html>"""

class TestMixkit(unittest.TestCase):
    def test_parse_free_license(self):
        item = stock.parse_mixkit_item(
            FREE_HTML,
            "https://mixkit.co/free-stock-video/shapes-in-space-of-a-supernova-10418/")
        self.assertEqual(item["license"], stock.MIXKIT_FREE_LICENSE)
        self.assertEqual((item["width"], item["height"]), (1080, 1920))
        self.assertEqual(item["duration"], 11)
        self.assertTrue(item["url"].endswith("10418-720.mp4"))
        self.assertFalse(item["attribution_required"])

    def test_register_rejeita_restricted(self):
        with self.assertRaises(ValueError):
            stock.register_mixkit_item(
                "https://mixkit.co/free-stock-video/above-desert-hills-15615/",
                html=RESTRICTED_HTML)

    def test_register_e_busca_no_registro(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td, \
             patch.object(stock.config, "DATA_DIR", Path(td)):
            item = stock.register_mixkit_item(
                "https://mixkit.co/free-stock-video/shapes-in-space-of-a-supernova-10418/",
                html=FREE_HTML)
            self.assertEqual(item["source"], "Mixkit")
            out = stock._mixkit("supernova space", 4, "video")
            self.assertEqual(len(out), 1)
            self.assertEqual(stock._mixkit("ocean", 4, "video"), [])
            self.assertEqual(stock._mixkit("supernova", 4, "image"), [])

    def test_browse_url(self):
        self.assertEqual(stock.mixkit_browse_url("space"),
                         "https://mixkit.co/free-stock-video/space/")

if __name__ == "__main__":
    unittest.main()
