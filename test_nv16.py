import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from bot import ContentError, TZ, canonical_link, choose, load_config, numeric_tokens, parse_feed
from youtube import dry_run, send_to_channel


class FeedTest(unittest.TestCase):
    def test_rss_and_atom(self):
        rss = b"""<rss><channel><item><title>Robots</title>
        <description>&lt;p&gt;AI summary&lt;/p&gt;</description>
        <link>https://example.org/robots?utm_source=rss&amp;id=1</link>
        <pubDate>Fri, 11 Dec 2026 12:00:00 GMT</pubDate></item></channel></rss>"""
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
        <title>Chip news</title><summary>New chip</summary>
        <link href="https://example.org/chip"/><updated>2026-12-11T12:00:00Z</updated>
        </entry></feed>"""
        self.assertEqual(parse_feed(rss, "RSS")[0]["link"], "https://example.org/robots?id=1")
        self.assertEqual(parse_feed(atom, "Atom")[0]["summary"], "New chip")
        for bad in ("ftp://example.org", "https://[broken", "https://user@example.org"):
            self.assertEqual(canonical_link(bad), "")

    def test_exactly_five_recent_distinct_news(self):
        now = datetime(2026, 12, 12, 17, tzinfo=TZ)
        now_iso = now.isoformat()
        titles = ["AI cho nông nghiệp", "AI trong trường học", "AI phân tích dữ liệu",
                  "AI đọc bản đồ", "AI theo dõi điện năng", "AI thiết kế robot"]
        items = [{"title": title, "summary": "Tin công nghệ", "link": f"https://example.org/{i}",
                  "published": now_iso} for i, title in enumerate(titles)]
        duplicate = dict(items[0], link="https://example.org/duplicate")
        early = dict(items[0], published="2026-11-01T12:00:00+07:00")
        self.assertEqual(choose([early, *items, duplicate], [" AI ", "ai"], 14, now), items[:5])
        with self.assertRaisesRegex(ContentError, "4/5"):
            choose(items[:4], ["AI"], 14, now)

    def test_number_formats_preserve_thousands_and_versions(self):
        self.assertEqual(numeric_tokens("1,000 và 1.000"), {"1000"})
        self.assertEqual(numeric_tokens("phiên bản 5.2 và 1.20.31"), {"5.2", "1.20.31"})

    def test_config_rejects_malformed_source(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cau-hinh.json"
            config = {"chu_de": "AI", "model": "qwen3:4b", "giong_doc": "vi",
                      "ngay_toi_da": 14, "toc_do_doc": 175, "tu_khoa": ["AI"],
                      "rss": [{"ten": "Demo", "url": "file:///tmp/feed.xml"}]}
            path.write_text(json.dumps(config), encoding="utf-8")
            with self.assertRaisesRegex(ContentError, "HTTPS"):
                load_config(path)


class FakeYouTube:
    def __init__(self, channel, *, owns_playlist=True):
        self.channel = channel
        self.owns_playlist = owns_playlist
        self.uploads = 0
        self.playlist_items = 0
        self.fail_playlist_once = False

    def channels(self):
        return SimpleNamespace(list=lambda **kw: SimpleNamespace(
            execute=lambda: {"items": [{"id": self.channel}]},
        ))

    def playlists(self):
        return SimpleNamespace(list=lambda **kw: SimpleNamespace(
            execute=lambda: {"items": [{"snippet": {"channelId": self.channel if self.owns_playlist else "other"}}]},
        ))

    def videos(self):
        def insert(**kwargs):
            self.uploads += 1
            payload = kwargs["body"]
            assert payload["status"]["privacyStatus"] == "private"
            self.upload_args = kwargs
            return SimpleNamespace(next_chunk=lambda **kw: (None, {"id": "du-lieu-gia", "status": payload["status"]}))
        return SimpleNamespace(insert=insert)

    def playlistItems(self):
        def insert(**kwargs):
            def execute():
                if self.fail_playlist_once:
                    self.fail_playlist_once = False
                    raise RuntimeError("Mất kết nối giả lập")
                self.playlist_items += 1
            return SimpleNamespace(execute=execute)
        return SimpleNamespace(
            list=lambda **kw: SimpleNamespace(execute=lambda: {"items": ["present"] if self.playlist_items else []}),
            insert=insert,
        )


class PublishTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.episode = Path(temporary.name)
        for filename in ("ban-tin.mp4", "podcast.mp3", "mo-ta-youtube.txt"):
            (self.episode / filename).write_bytes(b"test data")
        (self.episode / "bien-tap.json").write_text(
            json.dumps({"topic": "AI", "date": "2026-12-12"}), encoding="utf-8",
        )
        self.args = SimpleNamespace(episode=self.episode, channel_id="UC" + "1" * 22,
                                    playlist_id="PLdemo", privacy="private")

    def test_resumes_playlist_step_without_duplicate_video(self):
        client = FakeYouTube(self.args.channel_id)
        client.fail_playlist_once = True
        media_factory = lambda *args, **kwargs: "mock payload"
        with self.assertRaisesRegex(RuntimeError, "giả lập"):
            send_to_channel(client, self.args, media_factory)
        state = send_to_channel(client, self.args, media_factory)
        send_to_channel(client, self.args, media_factory)
        self.assertEqual((client.uploads, client.playlist_items), (1, 1))
        self.assertEqual(state["podcast_playlist"], "PLdemo")
        self.assertTrue((self.episode / "xuat-ban.json").is_file())

    def test_refuses_wrong_playlist_before_upload(self):
        client = FakeYouTube(self.args.channel_id, owns_playlist=False)
        with self.assertRaisesRegex(RuntimeError, "Playlist không tồn tại"):
            send_to_channel(client, self.args, None)
        self.assertEqual(client.uploads, 0)
        self.assertFalse((self.episode / "xuat-ban.json").exists())

    def test_preflight_validates_both_assets_without_writing_state(self):
        with redirect_stdout(io.StringIO()) as out:
            dry_run(self.args)
        self.assertIn("Chưa gửi yêu cầu tới YouTube", out.getvalue())
        self.assertFalse((self.episode / "xuat-ban.json").exists())
        (self.episode / "podcast.mp3").unlink()
        with self.assertRaisesRegex(RuntimeError, "podcast.mp3"):
            dry_run(self.args)


if __name__ == "__main__":
    unittest.main()
