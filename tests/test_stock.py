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
             patch.object(stock, "_pixabay", return_value=[]):
            r = stock.search("video", "q", limit=8)
        urls = [x["url"] for x in r["results"]]
        self.assertEqual(urls.count("https://x/1.mp4"), 1)
        self.assertEqual(urls[-1], "https://x/3.webm")  # mp4 primeiro

if __name__ == "__main__":
    unittest.main()
