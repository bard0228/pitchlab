import unittest

from pipeline.lyric_fetcher import (
    clean_netease_lrc,
    clean_title,
    fetch_online_lyrics,
    is_synced_lrc,
    split_artist_title,
)


class TestLyricFetcher(unittest.TestCase):
    def test_split_artist_title_and_clean_noise(self):
        t, a = split_artist_title("周杰倫 - 擱淺 (Official MV)")
        self.assertEqual(t, "擱淺")
        self.assertEqual(a, "周杰倫")
        self.assertEqual(clean_title("晴天 [動態歌詞]"), "晴天")

    def test_clean_netease_lrc_strips_head_and_tail_credits(self):
        raw = (
            "[00:00.00] 作词 : 宋健彰\n"
            "[00:01.00] 作曲 : 周杰伦\n"
            '{"t":0,"c":[{"tx":"json line"}]}\n'
            "[00:15.20] 久未放晴的天空\n"
            "[00:20.50] 依旧留着你的笑容\n"
            "[00:26.10] 哭过却无法掩埋歉疚\n"
            "[03:50.00] 制作人 : 周杰伦\n"
        )
        cleaned = clean_netease_lrc(raw)
        self.assertNotIn("作词", cleaned)
        self.assertNotIn("作曲", cleaned)
        self.assertNotIn("制作人", cleaned)
        self.assertNotIn("json line", cleaned)
        self.assertIn("久未放晴的天空", cleaned)
        self.assertTrue(is_synced_lrc(cleaned))

    def test_fetch_online_lyrics_lrclib_primary_hit(self):
        calls = []

        def fake_get(url, headers):
            calls.append(url)
            if "/api/get?" in url:
                return {
                    "id": 101,
                    "trackName": "擱淺",
                    "artistName": "周杰倫",
                    "duration": 238.0,
                    "instrumental": False,
                    "syncedLyrics": "[00:15.20] 久未放晴的天空\n[00:20.50] 依舊留著你的笑容\n[00:26.10] 哭過卻無法掩埋歉疚",
                }
            return []

        res = fetch_online_lyrics("周杰倫 - 擱淺", duration_sec=238.0, http_get=fake_get)
        self.assertEqual(res.status, "synced")
        self.assertEqual(res.source, "lrclib")
        self.assertIn("久未放晴的天空", res.lrc)
        self.assertEqual(len(calls), 1)

    def test_fetch_online_lyrics_falls_back_to_netease_when_lrclib_empty(self):
        def fake_get(url, headers):
            if "lrclib.net" in url:
                return [] if "/api/search" in url else None
            if "cloudsearch/pc" in url:
                return {
                    "code": 200,
                    "result": {
                        "songs": [
                            {
                                "id": 999,
                                "name": "擱淺",
                                "ar": [{"name": "周杰倫"}],
                                "dt": 238000,
                            },
                            {
                                "id": 888,
                                "name": "擱淺 (Live)",
                                "ar": [{"name": "周杰倫"}],
                                "dt": 300000,
                            },
                        ]
                    },
                }
            if "song/lyric" in url and "id=999" in url:
                return {
                    "code": 200,
                    "lrc": {
                        "lyric": (
                            "[00:00.00] 作詞 : 宋健彰\n"
                            "[00:15.20] 久未放晴的天空\n"
                            "[00:20.50] 依舊留著你的笑容\n"
                            "[00:26.10] 哭過卻無法掩埋歉疚\n"
                        )
                    },
                }
            return None

        res = fetch_online_lyrics("擱淺", artist="周杰倫", duration_sec=238.0, http_get=fake_get)
        self.assertEqual(res.status, "synced")
        self.assertEqual(res.source, "netease")
        self.assertNotIn("作詞", res.lrc)
        self.assertIn("久未放晴的天空", res.lrc)

    def test_fetch_online_lyrics_returns_plain_fallback_when_no_synced(self):
        def fake_get(url, headers):
            if "lrclib.net/api/search" in url:
                return [
                    {
                        "id": 202,
                        "trackName": "無時間軸歌曲",
                        "artistName": "測試歌手",
                        "duration": 200.0,
                        "instrumental": False,
                        "plainLyrics": "第一句歌詞\n第二句歌詞\n第三句歌詞",
                        "syncedLyrics": None,
                    }
                ]
            return None

        res = fetch_online_lyrics("無時間軸歌曲", artist="測試歌手", duration_sec=200.0, http_get=fake_get)
        self.assertEqual(res.status, "plain")
        self.assertEqual(res.source, "lrclib")
        self.assertIn("第一句歌詞", res.plain_text)

    def test_to_traditional_converts_simplified_lyrics(self):
        from pipeline.lyric_fetcher import to_traditional

        out = to_traditional("[00:12.418]你气息渗透变成 那片海 的气味")
        self.assertIn("氣息滲透變成", out)
        self.assertIn("氣味", out)


if __name__ == "__main__":
    unittest.main()
