"""Online synced-lyrics fetcher ported from 車機歌詞 (LyricBridge) v0.9.0.

Lookup priority:
1. LRCLIB (https://lrclib.net): /api/get -> /api/search (orig & t2s) -> /api/search?q=...
2. Netease Cloud Music (https://music.163.com): /api/cloudsearch/pc -> /api/song/lyric
3. Plain-text fallback from LRCLIB (caller can auto-align timestamps).

Uses only Python standard library for HTTP/JSON/matching, with optional OpenCC
for Traditional <-> Simplified Chinese conversion.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable


USER_AGENT = "PitchLab/1.0 (https://github.com/bard0228/pitchlab)"
LRCLIB_BASE = "https://lrclib.net"
NETEASE_BASE = "https://music.163.com"

_CREDIT_WORDS = (
    "作词", "作詞", "作曲", "编曲", "編曲", "制作", "製作", "监制", "監製",
    "词", "詞", "曲", "混音", "母带", "母帶", "录音", "錄音",
    "和声", "和聲", "和音", "合声", "吉他", "贝斯", "貝斯", "鼓", "键盘", "鍵盤",
    "钢琴", "鋼琴", "弦乐", "弦樂", "配唱", "演唱", "原唱", "人声", "人聲",
    "出品", "发行", "發行", "企划", "企劃", "统筹", "統籌", "鸣谢", "鳴謝",
    "版权", "版權", "封面", "设计", "設計", "推广", "推廣", "营销", "營銷", "监修",
    "op", "sp", "producer", "arrange", "compose", "lyric", "music", "mix",
    "master", "guitar", "bass", "drum", "keyboard", "piano", "vocal",
    "string", "record", "engineer", "program", "chorus",
)

_PURE_MUSIC_MARKERS = (
    "纯音乐，请欣赏",
    "純音樂，請欣賞",
    "纯音乐,请欣赏",
    "此歌曲为没有填词的纯音乐",
)

_NOISE_BRACKET_RE = re.compile(
    r"[\(\[（【](?:official\s*(?:mv|video|audio|lyric\s*video)?|mv|hd|hq|4k|"
    r"lyrics?|歌詞|动态歌词|動態歌詞|完整版|高音質|無損|live|現場版?|翻唱|cover)[\)\]）】]",
    re.IGNORECASE,
)
_TIMED_TAG_RE = re.compile(r"^(?:\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\])+")
_META_TAG_RE = re.compile(r"^\[[a-zA-Z]+:[^\]]*\]$")


_FALLBACK_T2S = str.maketrans({
    "關": "关", "詩": "诗", "還": "还", "愛": "爱", "夢": "梦", "風": "风",
    "雲": "云", "時": "时", "間": "间", "對": "对", "說": "说", "聽": "听",
    "開": "开", "門": "门", "長": "长", "東": "东", "車": "车", "馬": "马",
    "鳥": "鸟", "魚": "鱼", "飛": "飞", "畫": "画", "書": "书", "寫": "写",
    "語": "语", "詞": "词", "聲": "声", "響": "响", "樂": "乐", "動": "动",
    "靜": "静", "歡": "欢", "淚": "泪", "傷": "伤", "願": "愿", "記": "记",
    "憶": "忆", "歲": "岁", "無": "无", "與": "与", "為": "为", "這": "这",
    "個": "个", "們": "们", "來": "来", "進": "进", "過": "过", "錯": "错",
    "難": "难", "點": "点", "邊": "边", "頭": "头", "臉": "脸", "發": "发",
    "現": "现", "經": "经", "總": "总", "覺": "觉", "讓": "让", "給": "给",
    "從": "从", "離": "离", "別": "别", "誰": "谁", "麼": "么", "裡": "里",
    "後": "后", "舊": "旧", "見": "见", "親": "亲", "華": "华", "國": "国",
    "台": "台", "臺": "台", "灣": "湾", "萬": "万", "千": "千", "億": "亿",
})


_FALLBACK_S2T = str.maketrans({
    "关": "關", "诗": "詩", "还": "還", "爱": "愛", "梦": "夢", "风": "風",
    "云": "雲", "时": "時", "间": "間", "对": "對", "说": "說", "听": "聽",
    "开": "開", "门": "門", "长": "長", "东": "東", "车": "車", "马": "馬",
    "鸟": "鳥", "鱼": "魚", "飞": "飛", "画": "畫", "书": "書", "写": "寫",
    "语": "語", "词": "詞", "声": "聲", "响": "響", "乐": "樂", "动": "動",
    "静": "靜", "欢": "歡", "泪": "淚", "伤": "傷", "愿": "願", "记": "記",
    "忆": "憶", "岁": "歲", "无": "無", "与": "與", "为": "為", "这": "這",
    "个": "個", "们": "們", "来": "來", "进": "進", "过": "過", "错": "錯",
    "难": "難", "点": "點", "边": "邊", "头": "頭", "脸": "臉", "发": "發",
    "现": "現", "经": "經", "总": "總", "觉": "覺", "让": "讓", "给": "給",
    "从": "從", "离": "離", "别": "別", "谁": "誰", "么": "麼", "里": "裡",
    "后": "後", "旧": "舊", "见": "見", "亲": "親", "华": "華", "国": "國",
    "湾": "灣", "万": "萬", "亿": "億", "气": "氣", "渗": "滲", "变": "變",
    "讳": "諱", "于": "於", "热": "熱", "却": "卻", "浅": "淺", "没": "沒",
    "结": "結", "联": "聯", "恳": "懇", "应": "應", "验": "驗", "线": "線",
})


def _get_opencc_converters():
    try:
        from opencc import OpenCC  # type: ignore

        t2s = OpenCC("t2s")
        for cfg in ("s2twp", "s2t"):
            try:
                return t2s, OpenCC(cfg)
            except Exception:
                continue
        return t2s, None
    except Exception:
        return None, None


_T2S_CC, _S2T_CC = _get_opencc_converters()


def to_simplified(text: str) -> str:
    if not text:
        return text
    if _T2S_CC is not None:
        return _T2S_CC.convert(text)
    return text.translate(_FALLBACK_T2S)


def to_traditional(text: str) -> str:
    if not text:
        return text
    if _S2T_CC is not None:
        return _S2T_CC.convert(text)
    return text.translate(_FALLBACK_S2T)


def clean_title(title: str) -> str:
    cleaned = _NOISE_BRACKET_RE.sub("", title or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -_　")
    return cleaned or (title or "").strip()


def split_artist_title(raw_title: str, artist: str = "") -> tuple[str, str]:
    """If artist is empty and raw_title looks like 'Artist - Title', split it."""
    t = (raw_title or "").strip()
    a = (artist or "").strip()
    if a or " - " not in t:
        return clean_title(t), a
    left, right = t.split(" - ", 1)
    left, right = left.strip(), right.strip()
    if left and right:
        return clean_title(right), left
    return clean_title(t), ""


def _norm_text(s: str, normalizer: Callable[[str], str] = to_simplified) -> str:
    s = normalizer((s or "").strip().lower())
    s = re.sub(r"[\s\-_·・.,!?，。！？、'\"()\[\]（）【】]+", "", s)
    return s


def text_similarity(a: str, b: str, normalizer: Callable[[str], str] = to_simplified) -> float:
    na = _norm_text(a, normalizer)
    nb = _norm_text(b, normalizer)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        shorter, longer = min(len(na), len(nb)), max(len(na), len(nb))
        return 0.6 + 0.35 * (shorter / longer)
    ratio = SequenceMatcher(None, na, nb).ratio()
    return ratio if ratio >= 0.55 else 0.0


def duration_penalty(candidate_sec: float | None, wanted_sec: float | None) -> float:
    if not candidate_sec or not wanted_sec or candidate_sec <= 0 or wanted_sec <= 0:
        return 0.0
    diff = abs(candidate_sec - wanted_sec)
    if diff <= 2.0:
        return 0.0
    if diff <= 10.0:
        return 0.5
    if diff <= 30.0:
        return 1.0
    return 2.0


def _timed_text(line: str) -> str | None:
    s = line.strip()
    m = _TIMED_TAG_RE.match(s)
    if not m:
        return None
    return s[m.end():].strip()


def is_credit_text(text: str) -> bool:
    t = text.strip()
    idx = -1
    for ch in (":", "："):
        pos = t.find(ch)
        if pos != -1 and (idx == -1 or pos < idx):
            idx = pos
    if idx <= 0 or idx > 24:
        return False
    key = t[:idx].strip().lower()
    val = t[idx + 1:].strip()
    if not key or not val:
        return False
    return any(w in key for w in _CREDIT_WORDS)


def is_pure_music_lrc(lrc: str | None) -> bool:
    if not lrc or not lrc.strip():
        return False
    texts = []
    for raw in lrc.splitlines():
        txt = _timed_text(raw)
        if txt is None:
            txt = raw.strip()
        if txt:
            texts.append(txt)
    return len(texts) <= 3 and any(any(m in t for m in _PURE_MUSIC_MARKERS) for t in texts)


def clean_netease_lrc(lrc: str | None) -> str:
    if not lrc or not lrc.strip():
        return ""
    lines = [
        ln for ln in lrc.replace("\r\n", "\n").replace("\r", "\n").splitlines()
        if not ln.lstrip().startswith("{")
    ]

    def removable(line: str) -> bool:
        t = _timed_text(line)
        if t is None:
            return not line.strip()
        return t == "" or is_credit_text(t)

    def is_meta(line: str) -> bool:
        s = line.strip()
        return bool(_META_TAG_RE.match(s)) and _timed_text(s) is None

    start = 0
    while start < len(lines) and (removable(lines[start]) or is_meta(lines[start])):
        start += 1
    end = len(lines)
    while end > start and removable(lines[end - 1]):
        end -= 1

    meta = [ln for ln in lines[:start] if is_meta(ln)]
    return "\n".join(meta + lines[start:end]).strip()


def is_synced_lrc(lrc: str | None) -> bool:
    if not lrc or not lrc.strip():
        return False
    timed_non_empty: list[str] = []
    timestamps: set[str] = set()
    for raw in lrc.splitlines():
        s = raw.strip()
        m = _TIMED_TAG_RE.match(s)
        if not m:
            continue
        text = s[m.end():].strip()
        if text:
            timed_non_empty.append(text)
            timestamps.add(m.group(0))
    return len(timed_non_empty) >= 3 and len(timestamps) >= 3


@dataclass
class LyricCandidate:
    id: int
    track_name: str
    artist_name: str
    duration_sec: float | None
    instrumental: bool
    plain_lyrics: str | None
    synced_lyrics: str | None
    source: str = "lrclib"


@dataclass
class LyricLookupResult:
    status: str  # "synced" | "plain" | "instrumental" | "not_found"
    lrc: str = ""
    plain_text: str = ""
    source: str = ""
    matched_title: str = ""
    matched_artist: str = ""


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 10.0):
    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status in (400, 404):
                return None
            raw = resp.read(1024 * 1024).decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 404):
            return None
        return None
    except Exception:
        return None


def _score_candidate(
    c: LyricCandidate,
    title: str,
    artist: str,
    duration_sec: float | None,
) -> float:
    t_sim = max(
        text_similarity(c.track_name, title),
        text_similarity(clean_title(c.track_name), title),
    )
    a_sim = text_similarity(c.artist_name, artist) if artist else 0.0
    exact = 0.2 if text_similarity(c.track_name, title) >= 1.0 else 0.0
    return t_sim * 3.0 + a_sim * 2.0 + exact - duration_penalty(c.duration_sec, duration_sec)


def _pick_best(
    candidates: list[LyricCandidate],
    title: str,
    artist: str,
    duration_sec: float | None,
    require_name_match: bool = False,
) -> LyricCandidate | None:
    pool = candidates
    if require_name_match:
        pool = [
            c for c in candidates
            if max(
                text_similarity(c.track_name, title),
                text_similarity(clean_title(c.track_name), title),
            ) > 0
            and (not artist or text_similarity(c.artist_name, artist) > 0)
        ]
    if not pool:
        return None
    return max(pool, key=lambda c: _score_candidate(c, title, artist, duration_sec))


def _lrclib_record_to_candidate(rec: dict) -> LyricCandidate | None:
    if not isinstance(rec, dict):
        return None
    return LyricCandidate(
        id=int(rec.get("id") or 0),
        track_name=str(rec.get("trackName") or ""),
        artist_name=str(rec.get("artistName") or ""),
        duration_sec=float(rec["duration"]) if rec.get("duration") is not None else None,
        instrumental=bool(rec.get("instrumental")),
        plain_lyrics=rec.get("plainLyrics"),
        synced_lyrics=rec.get("syncedLyrics"),
        source="lrclib",
    )


def fetch_from_lrclib(
    title: str,
    artist: str = "",
    duration_sec: float | None = None,
    http_get: Callable[[str, dict[str, str] | None], object] = _http_get_json,
) -> LyricLookupResult:
    if not title.strip():
        return LyricLookupResult(status="not_found")

    seen: list[LyricCandidate] = []

    # 1) /api/get when artist is provided
    if artist.strip():
        params = {"track_name": title, "artist_name": artist}
        if duration_sec and duration_sec > 0:
            params["duration"] = str(int(round(duration_sec)))
        url = f"{LRCLIB_BASE}/api/get?{urllib.parse.urlencode(params)}"
        c = _lrclib_record_to_candidate(http_get(url, None))
        if c is not None:
            if c.instrumental:
                return LyricLookupResult(status="instrumental", source="lrclib", matched_title=c.track_name, matched_artist=c.artist_name)
            if is_synced_lrc(c.synced_lyrics):
                return LyricLookupResult(
                    status="synced",
                    lrc=to_traditional(c.synced_lyrics or "").strip() + "\n",
                    source="lrclib",
                    matched_title=c.track_name,
                    matched_artist=c.artist_name,
                )
            seen.append(c)

    # 2) Structured search
    def _search_lrclib(t: str, a: str) -> list[LyricCandidate]:
        p: dict[str, str] = {"track_name": t}
        if a.strip():
            p["artist_name"] = a
        data = http_get(f"{LRCLIB_BASE}/api/search?{urllib.parse.urlencode(p)}", None)
        if not isinstance(data, list):
            return []
        return [c for c in (_lrclib_record_to_candidate(r) for r in data) if c is not None]

    structured = _search_lrclib(title, artist)
    seen.extend(structured)
    best = _pick_best([c for c in structured if is_synced_lrc(c.synced_lyrics) and not c.instrumental], title, artist, duration_sec)
    if best:
        return LyricLookupResult(
            status="synced",
            lrc=to_traditional(best.synced_lyrics or "").strip() + "\n",
            source="lrclib",
            matched_title=best.track_name,
            matched_artist=best.artist_name,
        )

    # 3) Simplified Chinese retry
    s_title, s_artist = to_simplified(title), to_simplified(artist)
    if (s_title, s_artist) != (title, artist):
        simp_list = _search_lrclib(s_title, s_artist)
        seen.extend(simp_list)
        best = _pick_best([c for c in simp_list if is_synced_lrc(c.synced_lyrics) and not c.instrumental], title, artist, duration_sec)
        if best:
            return LyricLookupResult(
                status="synced",
                lrc=to_traditional(best.synced_lyrics or "").strip() + "\n",
                source="lrclib",
                matched_title=best.track_name,
                matched_artist=best.artist_name,
            )

    # 4) Loose keyword search
    kw = " ".join(part for part in (title, artist) if part.strip())
    loose_raw = http_get(f"{LRCLIB_BASE}/api/search?{urllib.parse.urlencode({'q': kw})}", None)
    if isinstance(loose_raw, list):
        loose = [c for c in (_lrclib_record_to_candidate(r) for r in loose_raw) if c is not None]
        seen.extend(loose)
        best = _pick_best(
            [c for c in loose if is_synced_lrc(c.synced_lyrics) and not c.instrumental],
            title,
            artist,
            duration_sec,
            require_name_match=True,
        )
        if best:
            return LyricLookupResult(
                status="synced",
                lrc=to_traditional(best.synced_lyrics or "").strip() + "\n",
                source="lrclib",
                matched_title=best.track_name,
                matched_artist=best.artist_name,
            )

    best_plain = _pick_best(
        [c for c in seen if (c.plain_lyrics or "").strip() and not c.instrumental],
        title,
        artist,
        duration_sec,
        require_name_match=True,
    )
    if best_plain:
        return LyricLookupResult(
            status="plain",
            plain_text=to_traditional(best_plain.plain_lyrics or "").strip(),
            source="lrclib",
            matched_title=best_plain.track_name,
            matched_artist=best_plain.artist_name,
        )

    return LyricLookupResult(status="not_found")


def fetch_from_netease(
    title: str,
    artist: str = "",
    duration_sec: float | None = None,
    http_get: Callable[[str, dict[str, str] | None], object] = _http_get_json,
) -> LyricLookupResult:
    if not title.strip():
        return LyricLookupResult(status="not_found")

    headers = {"Referer": f"{NETEASE_BASE}/"}
    keywords = " ".join(part for part in (to_simplified(title), to_simplified(artist)) if part.strip())
    search_url = f"{NETEASE_BASE}/api/cloudsearch/pc?{urllib.parse.urlencode({'s': keywords, 'type': 1, 'limit': 10, 'offset': 0})}"
    data = http_get(search_url, headers)
    if not isinstance(data, dict) or (data.get("code") not in (None, 200)):
        return LyricLookupResult(status="not_found")

    songs = (data.get("result") or {}).get("songs") or []
    scored: list[tuple[float, dict]] = []
    for song in songs:
        if not isinstance(song, dict):
            continue
        sid = song.get("id")
        sname = str(song.get("name") or "").strip()
        if not sid or not sname:
            continue
        dt_ms = song.get("dt")
        cand_sec = (float(dt_ms) / 1000.0) if dt_ms and dt_ms > 0 else None
        if cand_sec and duration_sec and duration_sec > 0 and abs(cand_sec - duration_sec) > 15.0:
            continue

        t_sim = max(text_similarity(sname, title), text_similarity(clean_title(sname), title))
        if t_sim <= 0:
            continue

        ar_names = [str(a.get("name") or "").strip() for a in (song.get("ar") or []) if isinstance(a, dict)]
        ar_joined = "/".join(n for n in ar_names if n)
        a_sim = max([text_similarity(n, artist) for n in ar_names + [ar_joined]] or [0.0]) if artist.strip() else 0.0
        if artist.strip() and a_sim <= 0:
            continue

        exact = 0.2 if text_similarity(sname, title) >= 1.0 else 0.0
        score = t_sim * 3.0 + a_sim * 2.0 + exact - duration_penalty(cand_sec, duration_sec)
        scored.append((score, song))

    scored.sort(key=lambda item: item[0], reverse=True)
    for _, song in scored[:2]:
        sid = song["id"]
        lyric_url = f"{NETEASE_BASE}/api/song/lyric?{urllib.parse.urlencode({'id': sid, 'lv': 1, 'tv': -1})}"
        ldata = http_get(lyric_url, headers)
        if not isinstance(ldata, dict) or (ldata.get("code") not in (None, 200)):
            continue
        if ldata.get("nolyric") or ldata.get("uncollected"):
            continue
        raw_lrc = ((ldata.get("lrc") or {}).get("lyric")) or ""
        if not raw_lrc.strip() or is_pure_music_lrc(raw_lrc):
            continue
        cleaned = clean_netease_lrc(raw_lrc)
        if is_synced_lrc(cleaned):
            ar_names = [str(a.get("name") or "").strip() for a in (song.get("ar") or []) if isinstance(a, dict)]
            return LyricLookupResult(
                status="synced",
                lrc=to_traditional(cleaned).strip() + "\n",
                source="netease",
                matched_title=str(song.get("name") or ""),
                matched_artist="/".join(n for n in ar_names if n),
            )

    return LyricLookupResult(status="not_found")


def fetch_online_lyrics(
    title: str,
    artist: str = "",
    duration_sec: float | None = None,
    http_get: Callable[[str, dict[str, str] | None], object] = _http_get_json,
) -> LyricLookupResult:
    """Chained lookup: LRCLIB first -> Netease fallback -> LRCLIB plain-text fallback."""
    clean_t, inferred_a = split_artist_title(title, artist)
    if not clean_t:
        return LyricLookupResult(status="not_found")

    first = fetch_from_lrclib(clean_t, inferred_a, duration_sec=duration_sec, http_get=http_get)
    if first.status in ("synced", "instrumental"):
        return first

    second = fetch_from_netease(clean_t, inferred_a, duration_sec=duration_sec, http_get=http_get)
    if second.status == "synced":
        return second

    return first
