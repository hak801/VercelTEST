from __future__ import annotations

import bisect
import difflib
import hashlib
import html
import json
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Optional

import requests

CACHE_VERSION = 3
CACHE_DIR = Path(tempfile.gettempdir()) / "spotify_lyrics_ipad_cache"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

LRCLIB_BASE = "https://lrclib.net/api"
VIBE_BASE = "https://apis.naver.com/vibeWeb/musicapiweb"
NETEASE_BASE = "https://music.163.com/api"
FLO_BASE = "https://www.music-flo.com/api"
GENIUS_BASE = "https://genius.com"
ITUNES_SEARCH_URL = "https://itunes.apple.com/search"

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15"
)
LRCLIB_UA = "SpotifyLyricsViewer-iPadOS/3.0 (https://github.com/local/spotify-lyrics-ipad)"


@dataclass
class TrackQuery:
    title: str
    artist: str = ""
    album: str = ""
    duration: float = 0.0

    @property
    def track_key(self) -> str:
        return f"{self.artist.strip().lower()}::{self.title.strip().lower()}"


@dataclass
class LyricLine:
    time: float
    text: str
    translation: str = ""


@dataclass
class LyricsResult:
    track_name: str
    artist_name: str
    album_name: str = ""
    duration: float = 0.0
    synced_lines: list[LyricLine] = field(default_factory=list)
    plain_lyrics: str = ""
    instrumental: bool = False
    source: str = ""

    @property
    def is_synced(self) -> bool:
        return len(self.synced_lines) > 0

    @property
    def has_lyrics(self) -> bool:
        return self.is_synced or bool(self.plain_lyrics.strip()) or self.instrumental

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["is_synced"] = self.is_synced
        data["has_lyrics"] = self.has_lyrics
        return data


@dataclass
class SearchCandidate:
    provider: str  # "VIBE" | "NetEase" | "FLO" | "LRCLIB" | "Genius"
    track_name: str
    artist_name: str
    artist_aliases: list[str] = field(default_factory=list)
    title_aliases: list[str] = field(default_factory=list)
    album_name: str = ""
    duration: float = 0.0
    has_synced: bool = False
    track_id: str = ""
    url: str = ""
    preloaded_result: Optional[LyricsResult] = None
    query_matched_by_provider: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "track_name": self.track_name,
            "artist_name": self.artist_name,
            "album_name": self.album_name,
            "duration": self.duration,
            "has_synced": self.has_synced,
            "track_id": self.track_id,
            "url": self.url,
            "preloaded_result": self.preloaded_result.to_dict() if self.preloaded_result else None,
        }


_TIMESTAMP_RE = re.compile(r"\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]")
_OFFSET_RE = re.compile(r"^\[offset:([+-]?\d+)\]$", re.IGNORECASE)
_INLINE_TAG_RE = re.compile(r"<\d{1,2}:\d{2}(?:[.:]\d{1,3})?>")
_META_TAG_RE = re.compile(r"^\[(ti|ar|al|au|length|by|re|ve):.*\]$", re.IGNORECASE)
_CREDIT_LINE_RE = re.compile(
    r"^(?:作词|作曲|编曲|制作人|混音|母带|录音|和声|吉他|贝斯|鼓|键盘|监制|出品|词|曲)\s*[:：]",
)
_HANGUL_RE = re.compile(r"[가-힣]")
_LATIN_RE = re.compile(r"[a-zA-Z]")

_UNICODE_PUNCT_TRANS = str.maketrans(
    {
        "\u2024": ".",
        "\uff0e": ".",
        "\uff08": "(",
        "\uff09": ")",
        "\uff3b": "[",
        "\uff3d": "]",
        "\uff1a": ":",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\uff5e": "~",
        "\u3000": " ",
    }
)


def normalize_unicode_punctuation(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text.translate(_UNICODE_PUNCT_TRANS)).strip()


_TITLE_CLEAN_PATTERNS = [
    re.compile(r"\s*[\(\[](?:feat\.?|ft\.?|featuring|with|narr\.?)\s*[^\)\]]+[\)\]]", re.IGNORECASE),
    re.compile(r"\s*[\(\[](?:prod\.?(?:\s+by)?|produced\s+by)\s+[^\)\]]+[\)\]]", re.IGNORECASE),
    re.compile(
        r"\s*[\(\[](?:remaster(?:ed)?(?:\s+\d{4})?|\d{4}\s+remaster(?:ed)?|"
        r"single\s+version|album\s+version|radio\s+edit|"
        r"(?:korean|japanese|english|acoustic|radio|original|full|short|tv|clean|explicit)\s+ver(?:sion|\.)?|"
        r"ver\.?\s*[\d\.a-z]*|bonus\s+track|"
        r"ost(?:\s+part\.?\s*\d+)?|original\s+(?:motion\s+picture\s+)?soundtrack(?:\s+part\.?\s*\d+)?|"
        r"from\s+[\"'][^\"\']+[\"']|"
        r"official\s+(?:audio|video|mv|m/v|music\s+video|lyric(?:s)?\s+video|visualizer)|"
        r"m/?v|music\s+video|lyric(?:s)?(?:\s+video)?|color\s+coded(?:\s+lyrics)?|"
        r"가사(?:/lyrics)?|한글\s*가사|eng\s*sub|sub|4k|hd|hq|audio|"
        r"explicit|clean|deluxe(?:\s+edition)?|live(?:\s+at\s+[^\)\]]+)?|acoustic)[\)\]]",
        re.IGNORECASE,
    ),
    re.compile(
        r"\s*[-–—]\s*(?:\d{4}\s+remaster(?:ed)?|remaster(?:ed)?(?:\s+\d{4})?|"
        r"single\s+version|radio\s+edit|official\s+(?:audio|video|mv|music\s+video)|"
        r"prod\.?(?:\s+by)?\s+.*|live(?:\s+.*)?|from\s+[\"'].*)$",
        re.IGNORECASE,
    ),
    re.compile(r"\s*#\S+"),
]

_INST_MARKER_RE = re.compile(
    r"[\(\[]\s*(?:inst\.?|instrumental|mr|반주)\s*[\)\]]|\binst\.?$",
    re.IGNORECASE,
)
_VIDEO_PIPE_SUFFIX_RE = re.compile(r"\s*[\|｜]\s*.*$")
_LEADING_TAG_RE = re.compile(
    r"^(?:\[[^\]]{1,28}\]\s*|\((?:mv|m/v|official|live|가사|4k|hd)\)\s*)+",
    re.IGNORECASE,
)
_CHANNEL_SUFFIX_RE = re.compile(
    r"\s*(?:-\s*topic|official(?:\s+channel)?|vevo|music|tv)$",
    re.IGNORECASE,
)
_GENERIC_CHANNELS = {
    "youtube",
    "1thek",
    "1thek (원더케이)",
    "hybe labels",
    "smtown",
    "jyp entertainment",
    "yg entertainment",
    "stone music entertainment",
    "starship",
    "genie music",
    "bugs",
    "딩고 뮤직 / dingo music",
    "dingo freestyle",
    "kbs kpop",
    "mbc kpop",
    "sbs kpop",
    "mnet k-pop",
    "warner music korea",
    "sony music",
    "universal music",
    "lyrics",
}

_CHO = [
    "g", "kk", "n", "d", "tt", "r", "m", "b", "pp",
    "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h",
]
_JUNG = [
    "a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae",
    "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i",
]
_JONG = [
    "", "k", "k", "k", "n", "n", "n", "t", "l", "l", "l", "l", "l", "l",
    "l", "l", "m", "p", "p", "t", "t", "ng", "t", "t", "k", "t", "p", "t",
]

_STOP_WORDS = {
    "the", "a", "an", "of", "in", "on", "to", "my", "your", "our", "and",
    "나의", "너의", "우리", "우리의", "내", "네", "그", "이", "저",
}

_SURNAME_ROMAN_PREFIXES: dict[str, tuple[str, ...]] = {
    "이": ("lee", "yi", "rhee", "i"),
    "박": ("park", "pak", "bak"),
    "김": ("kim", "gim"),
    "최": ("choi", "choe", "chae"),
    "정": ("jung", "jeong", "chung"),
    "강": ("kang", "gang"),
    "조": ("cho", "jo"),
    "윤": ("yoon", "yun"),
    "장": ("jang", "chang"),
    "임": ("lim", "im", "yim"),
    "한": ("han",),
    "오": ("oh", "o"),
    "서": ("seo", "suh"),
    "신": ("shin", "sin"),
    "권": ("kwon", "gwon"),
    "황": ("hwang",),
    "안": ("ahn", "an"),
    "송": ("song",),
    "전": ("jeon", "jun", "chun"),
    "홍": ("hong",),
    "유": ("yoo", "yu", "ryu"),
    "류": ("ryu", "yoo", "yu"),
    "백": ("baek", "baik", "paik"),
}

_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z])(?=[A-Z])|(?=[A-Z][a-z])(?<=[A-Z])")
_FEATURED_ARTIST_RE = re.compile(
    r"[\(\[](?:feat\.?|ft\.?|featuring|with|narr\.?)\s*([^\)\]]+)[\)\]]",
    re.IGNORECASE,
)


def romanize_hangul(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:
            idx = code - 0xAC00
            cho = idx // 588
            jung = (idx % 588) // 28
            jong = idx % 28
            out.append(_CHO[cho] + _JUNG[jung] + _JONG[jong])
        else:
            out.append(ch.lower())
    return "".join(out)


def _phonetic_key(latin: str) -> str:
    s = re.sub(r"[^a-z0-9]", "", latin.lower())
    s = s.replace("eo", "u").replace("eu", "u").replace("oo", "u")
    s = s.replace("ae", "e").replace("oe", "e").replace("yeo", "yo")
    s = s.replace("ch", "j").replace("ck", "k").replace("kk", "k")
    s = s.replace("pp", "p").replace("tt", "t").replace("ss", "s").replace("jj", "j")
    s = s.replace("g", "k").replace("d", "t").replace("b", "p").replace("r", "l").replace("y", "i")
    s = re.sub(r"(.)\1+", r"\1", s)
    return s


def split_camel_case(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text).strip()


def _extract_hangul_aliases_from_artist(artist_text: str) -> list[str]:
    found: list[str] = []
    for m in re.finditer(r"[\(（]([^\)）]{1,30})[\)）]", artist_text or ""):
        inner = m.group(1).strip()
        if _HANGUL_RE.search(inner) and inner not in found:
            found.append(inner)
    return found


def _cross_script_similarity(a: str, b: str) -> float:
    a_has_ko = bool(_HANGUL_RE.search(a))
    b_has_ko = bool(_HANGUL_RE.search(b))
    a_has_lat = bool(_LATIN_RE.search(a))
    b_has_lat = bool(_LATIN_RE.search(b))

    if not ((a_has_ko and not b_has_ko and b_has_lat) or (b_has_ko and not a_has_ko and a_has_lat)):
        return 0.0

    ko_str, lat_str = (a, b) if a_has_ko else (b, a)
    ko_clean = re.sub(r"\s+", "", ko_str.strip())
    lat_key = _phonetic_key(lat_str)
    if len(lat_key) < 3:
        return 0.0

    roman_candidates: list[str] = [romanize_hangul(ko_clean)]
    if len(ko_clean) >= 2 and all(0xAC00 <= ord(c) <= 0xD7A3 for c in ko_clean):
        given = romanize_hangul(ko_clean[1:])
        if len(ko_clean) == 3:
            roman_candidates.append(given)
        for pref in _SURNAME_ROMAN_PREFIXES.get(ko_clean[0], ()):
            roman_candidates.append(pref + given)

    best = 0.0
    for rom in roman_candidates:
        v_key = _phonetic_key(rom)
        if not v_key:
            continue
        if v_key == lat_key:
            return 0.94
        ratio = difflib.SequenceMatcher(None, v_key, lat_key).ratio()
        if ratio >= 0.80:
            best = max(best, ratio * 0.90)
    return best


def extract_featured_artists(title: str) -> list[str]:
    norm = normalize_unicode_punctuation(title)
    out: list[str] = []
    for m in _FEATURED_ARTIST_RE.finditer(norm):
        raw = m.group(1).strip()
        for part in re.split(r"\s*(?:,|&|/|\band\b)\s*", raw, flags=re.IGNORECASE):
            cleaned = part.strip()
            if cleaned and cleaned not in out:
                out.append(cleaned)
    return out


def clean_title(title: str) -> str:
    cleaned = normalize_unicode_punctuation(title)
    cleaned = _LEADING_TAG_RE.sub("", cleaned).strip()
    cleaned = _VIDEO_PIPE_SUFFIX_RE.sub("", cleaned).strip()
    for pat in _TITLE_CLEAN_PATTERNS:
        cleaned = pat.sub("", cleaned).strip()
    if len(cleaned) >= 2 and cleaned[0] in "'\"「『" and cleaned[-1] in "'\"」』":
        cleaned = cleaned[1:-1].strip()
    return cleaned or normalize_unicode_punctuation(title)


def extract_title_variants(title: str) -> list[str]:
    cleaned = clean_title(title)
    variants: list[str] = []
    if cleaned:
        variants.append(cleaned)
    m = re.match(r"^(.+?)\s*[\(（]([^\)）]{2,})[\)）]\s*$", cleaned)
    if m:
        main_part = m.group(1).strip()
        sub_part = m.group(2).strip()
        if main_part and main_part not in variants:
            variants.append(main_part)
        if sub_part and not _INST_MARKER_RE.search(f"({sub_part})") and sub_part not in variants:
            variants.append(sub_part)
    return variants or [title.strip()]


def primary_artist(artist: str) -> str:
    if not artist:
        return ""
    parts = re.split(
        r"\s*(?:,|;|/|&|\bx\b|\bfeat\.?\b|\bft\.?\b)\s*",
        artist,
        maxsplit=1,
        flags=re.IGNORECASE,
    )
    return parts[0].strip() or artist.strip()


def clean_channel_artist(artist: str) -> str:
    if not artist:
        return ""
    low = artist.strip().lower()
    if low in _GENERIC_CHANNELS or any(
        g in low
        for g in (
            "1thek",
            "hybe labels",
            "stone music",
            "dingo",
            "kbs kpop",
            "mbc kpop",
            "sbs kpop",
        )
    ):
        return ""
    return _CHANNEL_SUFFIX_RE.sub("", artist.strip()).strip()


def _normalize_text(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^\w\s가-힣ぁ-んァ-ヶ一-龥]", "", text)
    text = re.sub(r"\s+", " ", text)
    return text


def _similarity(a: str, b: str) -> float:
    na, nb = _normalize_text(a), _normalize_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0

    cross = _cross_script_similarity(na, nb)
    if cross > 0.0:
        return cross

    na_ns = na.replace(" ", "")
    nb_ns = nb.replace(" ", "")
    if na_ns == nb_ns:
        return 0.98
    if (_HANGUL_RE.search(na_ns) and _HANGUL_RE.search(nb_ns)) and max(len(na_ns), len(nb_ns)) <= 4:
        return 0.0

    toks_a = [t for t in na.split() if t]
    toks_b = [t for t in nb.split() if t]
    if len(toks_a) >= 2 and len(toks_b) >= 2:
        core_a = [t for t in toks_a if t not in _STOP_WORDS]
        core_b = [t for t in toks_b if t not in _STOP_WORDS]
        if core_a and core_b:
            core_sim = difflib.SequenceMatcher(None, " ".join(core_a), " ".join(core_b)).ratio()
            if core_sim < 0.45:
                return core_sim * 0.5

    shorter, longer = (na, nb) if len(na) <= len(nb) else (nb, na)
    if len(shorter) >= 3 and shorter in longer:
        ratio = len(shorter) / len(longer)
        if ratio >= 0.50:
            return 0.82 + 0.14 * ratio
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _best_title_similarity(target_title: str, cand_title: str, cand_aliases: list[str]) -> float:
    target_vars = extract_title_variants(target_title)
    cand_vars: list[str] = []
    for raw in [cand_title] + list(cand_aliases):
        if raw:
            for v in extract_title_variants(raw):
                if v not in cand_vars:
                    cand_vars.append(v)

    best = 0.0
    for tv in target_vars:
        for cv in cand_vars:
            sim = _similarity(tv, cv)
            if sim > best:
                best = sim
                if best >= 0.99:
                    return 1.0
    return best


def _best_artist_similarity(target_artist: str, candidate_artists: list[str]) -> float:
    if not target_artist or not candidate_artists:
        return 0.0

    target_parts = [
        p.strip()
        for p in re.split(
            r"\s*(?:,|;|/|&|\bx\b|\bfeat\.?\b|\bft\.?\b)\s*",
            target_artist,
            flags=re.IGNORECASE,
        )
        if p.strip()
    ]
    if target_artist.strip() not in target_parts:
        target_parts.insert(0, target_artist.strip())

    expanded_cands: list[str] = []
    for raw in candidate_artists:
        if not raw:
            continue
        expanded_cands.append(raw)
        for sub in re.split(r"\s*(?:,|/|&|\band\b)\s*", raw, flags=re.IGNORECASE):
            sub = sub.strip()
            if sub:
                expanded_cands.append(sub)
                m = re.match(r"^(.+?)\s*[\(（](.+?)[\)）]$", sub)
                if m:
                    expanded_cands.append(m.group(1).strip())
                    expanded_cands.append(m.group(2).strip())

    best = 0.0
    for tp in target_parts:
        for cp in expanded_cands:
            sim = _similarity(tp, cp)
            if sim > best:
                best = sim
                if best >= 0.99:
                    return 1.0
    return best


def extract_artist_title_from_media(title: str, artist: str) -> tuple[str, str]:
    cleaned = clean_title(title)
    cleaned_artist = clean_channel_artist(artist)

    sep_match = re.split(r"\s+[-–—]\s+", cleaned, maxsplit=1)
    if len(sep_match) == 2:
        left, right = sep_match[0].strip(), sep_match[1].strip()
        if left and right:
            if len(right) >= 2 and right[0] in "'\"「『" and right[-1] in "'\"」』":
                right = right[1:-1].strip()
            return clean_title(right), primary_artist(left)

    return cleaned, primary_artist(cleaned_artist or artist)


def parse_lrc(lrc_text: str, strip_credits: bool = True) -> list[LyricLine]:
    if not lrc_text or not lrc_text.strip():
        return []

    offset_sec = 0.0
    entries: list[LyricLine] = []

    for raw_line in lrc_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        offset_match = _OFFSET_RE.match(line)
        if offset_match:
            try:
                offset_sec = int(offset_match.group(1)) / 1000.0
            except ValueError:
                pass
            continue

        if _META_TAG_RE.match(line):
            continue

        matches = list(_TIMESTAMP_RE.finditer(line))
        if not matches:
            continue

        text = _TIMESTAMP_RE.sub("", line)
        text = _INLINE_TAG_RE.sub("", text).strip()

        if strip_credits and text and _CREDIT_LINE_RE.match(text):
            continue

        for m in matches:
            minutes = int(m.group(1))
            seconds = int(m.group(2))
            frac_str = m.group(3)
            if frac_str is None:
                frac = 0.0
            elif len(frac_str) == 1:
                frac = int(frac_str) / 10.0
            elif len(frac_str) == 2:
                frac = int(frac_str) / 100.0
            else:
                frac = int(frac_str[:3]) / 1000.0

            timestamp = max(0.0, minutes * 60.0 + seconds + frac - offset_sec)
            entries.append(LyricLine(time=timestamp, text=text))

    entries.sort(key=lambda item: item.time)

    cleaned_entries: list[LyricLine] = []
    for entry in entries:
        if not entry.text and cleaned_entries and not cleaned_entries[-1].text:
            continue
        cleaned_entries.append(entry)

    return cleaned_entries


def parse_vibe_sync_lyric(raw_lyric: str) -> list[LyricLine]:
    if not raw_lyric or not raw_lyric.strip():
        return []
    entries: list[LyricLine] = []
    for chunk in raw_lyric.split("#"):
        chunk = chunk.strip()
        if not chunk or "|" not in chunk:
            continue
        ts_str, text = chunk.split("|", 1)
        try:
            ts = float(ts_str.strip())
        except ValueError:
            continue
        entries.append(LyricLine(time=max(0.0, ts), text=text.strip()))
    entries.sort(key=lambda x: x.time)
    return entries


def _parse_play_time(play_time: str) -> float:
    if not play_time:
        return 0.0
    parts = play_time.strip().split(":")
    try:
        nums = [int(p) for p in parts]
        if len(nums) == 2:
            return float(nums[0] * 60 + nums[1])
        if len(nums) == 3:
            return float(nums[0] * 3600 + nums[1] * 60 + nums[2])
    except ValueError:
        pass
    return 0.0


class _GeniusLyricsParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._in_container = 0
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        attr_map = dict(attrs)
        if tag == "div" and attr_map.get("data-lyrics-container") == "true":
            self._in_container += 1
            if self._chunks and not self._chunks[-1].endswith("\n"):
                self._chunks.append("\n")
            return
        if self._in_container > 0:
            if attr_map.get("data-exclude-from-selection") == "true":
                self._skip_depth += 1
                return
            if self._skip_depth > 0:
                if tag in ("div", "span", "button", "header", "section"):
                    self._skip_depth += 1
                return
            if tag == "div":
                self._in_container += 1
            elif tag == "br":
                self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._skip_depth > 0:
            if tag in ("div", "span", "button", "header", "section"):
                self._skip_depth -= 1
            return
        if self._in_container > 0 and tag == "div":
            self._in_container -= 1
            if self._in_container == 0:
                self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_container > 0 and self._skip_depth == 0:
            self._chunks.append(data)

    def get_lyrics(self) -> str:
        raw = html.unescape("".join(self._chunks))
        lines = [ln.rstrip() for ln in raw.splitlines()]
        out: list[str] = []
        for ln in lines:
            if not ln.strip():
                if out and out[-1] != "":
                    out.append("")
            else:
                out.append(ln)
        return "\n".join(out).strip()


def find_active_line_index(lines: list[LyricLine], current_time: float) -> int:
    if not lines:
        return -1
    times = [line.time for line in lines]
    return bisect.bisect_right(times, current_time) - 1


def _cache_path(track_key: str) -> Path:
    digest = hashlib.sha256(track_key.encode("utf-8")).hexdigest()[:24]
    return CACHE_DIR / f"{digest}.json"


def load_cached_lyrics(track_key: str) -> Optional[LyricsResult]:
    path = _cache_path(track_key)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if int(data.get("cache_version", 1)) < CACHE_VERSION:
            return None
        lines = [
            LyricLine(time=float(x["time"]), text=str(x["text"]))
            for x in data.get("synced_lines", [])
        ]
        src = str(data.get("source", "캐시"))
        if "(캐시)" not in src:
            src = f"{src} (캐시)"
        return LyricsResult(
            track_name=data.get("track_name", ""),
            artist_name=data.get("artist_name", ""),
            album_name=data.get("album_name", ""),
            duration=float(data.get("duration", 0.0)),
            synced_lines=lines,
            plain_lyrics=data.get("plain_lyrics", ""),
            instrumental=bool(data.get("instrumental", False)),
            source=src,
        )
    except Exception:
        return None


def save_cached_lyrics(track_key: str, result: LyricsResult) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "cache_version": CACHE_VERSION,
            "track_name": result.track_name,
            "artist_name": result.artist_name,
            "album_name": result.album_name,
            "duration": result.duration,
            "synced_lines": [{"time": ln.time, "text": ln.text} for ln in result.synced_lines],
            "plain_lyrics": result.plain_lyrics,
            "instrumental": result.instrumental,
            "source": result.source.replace(" (캐시)", ""),
        }
        _cache_path(track_key).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def _lrclib_item_to_result(item: dict[str, Any], source: str = "LRCLIB") -> LyricsResult:
    synced_raw = item.get("syncedLyrics") or ""
    plain_raw = item.get("plainLyrics") or ""
    synced_lines = parse_lrc(synced_raw, strip_credits=False)
    return LyricsResult(
        track_name=str(item.get("trackName") or item.get("name") or ""),
        artist_name=str(item.get("artistName") or ""),
        album_name=str(item.get("albumName") or ""),
        duration=float(item.get("duration") or 0.0),
        synced_lines=synced_lines,
        plain_lyrics=plain_raw.strip(),
        instrumental=bool(item.get("instrumental", False)),
        source=source,
    )


def _is_different_script(a: str, b: str) -> bool:
    cjk_re = re.compile(r"[가-힣ぁ-んァ-ヶ一-龥]")
    return bool(cjk_re.search(a)) != bool(cjk_re.search(b))


def score_candidate(
    cand: SearchCandidate,
    target_title: str,
    target_artist: str,
    target_album: str = "",
    target_duration: float = 0.0,
    target_featured: Optional[list[str]] = None,
) -> float:
    if _INST_MARKER_RE.search(cand.track_name) and not _INST_MARKER_RE.search(target_title):
        return -1.0

    title_sim = _best_title_similarity(target_title, cand.track_name, cand.title_aliases)
    all_cand_artists = [cand.artist_name] + list(cand.artist_aliases)
    artist_sim = _best_artist_similarity(target_artist, all_cand_artists) if target_artist else 0.0
    album_sim = _similarity(target_album, cand.album_name) if (target_album and cand.album_name) else 0.0

    featured_bonus = 0.0
    if target_featured:
        cand_feat_pool = list(all_cand_artists) + extract_featured_artists(cand.track_name)
        for feat_name in target_featured:
            if _best_artist_similarity(feat_name, cand_feat_pool) >= 0.75:
                featured_bonus = 35.0
                break

    exact_dur_match = (
        target_duration > 10.0
        and cand.duration > 10.0
        and abs(target_duration - cand.duration) <= 3.0
    )
    if title_sim < 0.65:
        different_script = _is_different_script(clean_title(target_title), clean_title(cand.track_name))
        if not (different_script and album_sim >= 0.78 and artist_sim >= 0.60 and exact_dur_match):
            return -1.0

    if target_artist:
        if artist_sim < 0.55 and album_sim < 0.72:
            if not (cand.query_matched_by_provider and title_sim >= 0.92 and (exact_dur_match or target_duration <= 10.0)):
                return -1.0
    else:
        if title_sim < 0.80:
            return -1.0

    dur_bonus = 0.0
    if target_duration > 10.0 and cand.duration > 10.0:
        diff = abs(target_duration - cand.duration)
        if diff <= 3.0:
            dur_bonus = 24.0
        elif diff <= 8.0:
            dur_bonus = 12.0
        elif diff <= 18.0:
            dur_bonus = 2.0
        elif diff <= 35.0 and (artist_sim >= 0.85 and album_sim >= 0.70):
            dur_bonus = -5.0
        else:
            return -1.0

    score = title_sim * 50.0 + artist_sim * 42.0 + album_sim * 25.0 + dur_bonus + featured_bonus
    if cand.has_synced:
        score += 32.0
    if cand.query_matched_by_provider:
        score += 6.0
    return score


def resolve_search_aliases_with_gemini(
    api_key: str,
    model: str,
    title: str,
    artist: str,
    album: str = "",
    timeout: float = 8.0,
) -> list[tuple[str, str]]:
    key = (api_key or os.environ.get("GEMINI_API_KEY") or "").strip()
    mdl = (model or "").strip()
    if not key or not mdl or not title.strip():
        return []

    url = f"{GEMINI_API_BASE}/{mdl}:generateContent"
    prompt = (
        "Given a music track's metadata from Spotify, provide up to 3 alternative "
        "(artist, title) search pairs that Korean/Japanese/Chinese/global music databases "
        "(like Naver VIBE, FLO, NetEase, LRCLIB) commonly index this exact song under.\n"
        "Include official Korean artist/title names, original Japanese/Kanji titles, or alternate stage names.\n"
        "Return ONLY JSON in this exact format:\n"
        '{"aliases": [{"artist": "...", "title": "..."}]}\n'
        "If unsure, return an empty list.\n\n"
        f"Artist: {artist}\n"
        f"Title: {title}\n"
        f"Album: {album}\n"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.1,
            "maxOutputTokens": 256,
        },
    }
    try:
        resp = requests.post(url, params={"key": key}, json=payload, timeout=timeout)
        if resp.status_code != 200:
            return []
        candidates = resp.json().get("candidates") or []
        if not candidates:
            return []
        parts = candidates[0].get("content", {}).get("parts") or []
        raw = "".join(str(p.get("text") or "") for p in parts).strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        items = data.get("aliases") if isinstance(data, dict) else []
        if not isinstance(items, list):
            return []
        out: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for item in items[:3]:
            if not isinstance(item, dict):
                continue
            a = str(item.get("artist") or "").strip()
            t = str(item.get("title") or "").strip()
            if t and (a.lower(), t.lower()) not in seen:
                seen.add((a.lower(), t.lower()))
                out.append((a, t))
        return out
    except Exception:
        return []


class LyricsFetcher:
    """
    Serverless-ready parallel multi-source lyrics engine combining:
    1. Naver VIBE (official Korean synced lyrics)
    2. NetEase Cloud Music 163 (massive Korean/hip-hop/global synced LRC)
    3. FLO (Korean domestic platform & stage-name alias bridge)
    4. LRCLIB (global synced LRC)
    5. Genius (broad plain lyrics fallback)
    """

    def __init__(
        self,
        timeout: float = 6.5,
        gemini_api_key: str = "",
        gemini_model: str = "",
    ) -> None:
        self._timeout = timeout
        self._gemini_api_key = gemini_api_key.strip()
        self._gemini_model = gemini_model.strip()

    def _new_session(self, user_agent: str = BROWSER_UA) -> requests.Session:
        sess = requests.Session()
        sess.headers.update(
            {
                "User-Agent": user_agent,
                "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
            }
        )
        return sess

    def _lookup_itunes_aliases(
        self,
        title: str,
        artist: str,
        album: str = "",
        duration: float = 0.0,
    ) -> list[tuple[str, str]]:
        term = f"{artist} {title}".strip()
        if not term:
            return []

        def _query_store(country: str) -> list[dict[str, Any]]:
            sess = self._new_session()
            try:
                resp = sess.get(
                    ITUNES_SEARCH_URL,
                    params={
                        "term": term,
                        "media": "music",
                        "entity": "song",
                        "country": country,
                        "limit": 5,
                    },
                    timeout=min(4.5, self._timeout),
                )
                if resp.status_code == 200:
                    return list(resp.json().get("results") or [])
            except Exception:
                pass
            return []

        raw_items: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=2) as pool:
            futs = [pool.submit(_query_store, c) for c in ("kr", "jp")]
            for fut in as_completed(futs):
                try:
                    raw_items.extend(fut.result())
                except Exception:
                    pass

        aliases: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        orig_norm = (_normalize_text(artist), _normalize_text(title))

        for item in raw_items:
            if not isinstance(item, dict):
                continue
            it_title = clean_title(str(item.get("trackName") or ""))
            it_artist = primary_artist(str(item.get("artistName") or ""))
            it_album = str(item.get("collectionName") or "")
            it_dur = float(item.get("trackTimeMillis") or 0.0) / 1000.0
            if not it_title or not it_artist:
                continue

            dur_ok = duration > 10.0 and it_dur > 10.0 and abs(duration - it_dur) <= 5.5
            title_sim = _best_title_similarity(title, it_title, [])
            artist_sim = _best_artist_similarity(artist, [it_artist]) if artist else 0.0
            album_sim = _similarity(album, it_album) if (album and it_album) else 0.0

            if duration > 10.0 and it_dur > 10.0 and abs(duration - it_dur) > 12.0:
                continue
            if not (dur_ok or title_sim >= 0.72 or (album_sim >= 0.72 and artist_sim >= 0.50)):
                continue

            key = (_normalize_text(it_artist), _normalize_text(it_title))
            if key == orig_norm or key in seen:
                continue
            seen.add(key)
            aliases.append((it_artist, it_title))
        return aliases[:4]

    def _search_by_alias_pairs(
        self,
        alias_pairs: list[tuple[str, str]],
        orig_artist: str,
        orig_title: str,
    ) -> list[SearchCandidate]:
        if not alias_pairs:
            return []

        collected: list[SearchCandidate] = []
        with ThreadPoolExecutor(max_workers=6) as pool:
            fut_map = {}
            for a_artist, a_title in alias_pairs[:3]:
                q = f"{a_artist} {a_title}".strip()
                fut_map[pool.submit(self._search_vibe, q)] = (a_artist, a_title)
                fut_map[pool.submit(self._search_netease, q)] = (a_artist, a_title)
                fut_map[pool.submit(self._search_flo, q)] = (a_artist, a_title)
                fut_map[pool.submit(self._search_lrclib, a_title, a_artist)] = (a_artist, a_title)

            for fut in as_completed(fut_map):
                a_artist, a_title = fut_map[fut]
                try:
                    items = fut.result()
                except Exception:
                    items = []
                for it in items:
                    t_match = _best_title_similarity(a_title, it.track_name, it.title_aliases) >= 0.72
                    a_match = (
                        not a_artist
                        or _best_artist_similarity(a_artist, [it.artist_name] + it.artist_aliases) >= 0.55
                    )
                    if t_match and a_match:
                        if orig_artist and orig_artist not in it.artist_aliases:
                            it.artist_aliases = list(it.artist_aliases) + [orig_artist]
                        if orig_title and orig_title not in it.title_aliases:
                            it.title_aliases = list(it.title_aliases) + [orig_title]
                        collected.append(it)
        return collected

    def _search_lrclib(
        self,
        title: str,
        artist: str,
        album: str = "",
        duration: float = 0.0,
    ) -> list[SearchCandidate]:
        sess = self._new_session(LRCLIB_UA)
        out: list[SearchCandidate] = []
        seen_ids: set[str] = set()

        def _add_items(items: Any) -> None:
            if not isinstance(items, list):
                return
            for item in items:
                if not isinstance(item, dict):
                    continue
                if not (item.get("syncedLyrics") or item.get("plainLyrics") or item.get("instrumental")):
                    continue
                lid = str(item.get("id") or f"{item.get('trackName')}::{item.get('artistName')}")
                if lid in seen_ids:
                    continue
                seen_ids.add(lid)
                res = _lrclib_item_to_result(item, source="LRCLIB")
                out.append(
                    SearchCandidate(
                        provider="LRCLIB",
                        track_name=res.track_name,
                        artist_name=res.artist_name,
                        album_name=res.album_name,
                        duration=res.duration,
                        has_synced=res.is_synced,
                        track_id=lid,
                        preloaded_result=res,
                    )
                )

        if title and artist:
            params: dict[str, Any] = {"track_name": title, "artist_name": artist}
            if album:
                params["album_name"] = album
            if duration > 1.0:
                params["duration"] = int(round(duration))
            try:
                resp = sess.get(f"{LRCLIB_BASE}/get", params=params, timeout=self._timeout)
                if resp.status_code == 200 and isinstance(resp.json(), dict):
                    _add_items([resp.json()])
            except Exception:
                pass

            try:
                resp = sess.get(
                    f"{LRCLIB_BASE}/search",
                    params={"track_name": title, "artist_name": artist},
                    timeout=self._timeout,
                )
                if resp.status_code == 200:
                    _add_items(resp.json())
            except Exception:
                pass

        q = f"{artist} {title}".strip() if artist else title.strip()
        if q:
            try:
                resp = sess.get(f"{LRCLIB_BASE}/search", params={"q": q}, timeout=self._timeout)
                if resp.status_code == 200:
                    _add_items(resp.json())
            except Exception:
                pass

        return out

    def _search_vibe(self, query: str) -> list[SearchCandidate]:
        query = query.strip()
        if not query:
            return []
        sess = self._new_session()
        try:
            resp = sess.get(
                f"{VIBE_BASE}/v4/searchall",
                params={"query": query, "sort": "RELEVANCE", "vid": "1"},
                headers={"Accept": "application/json"},
                timeout=self._timeout,
            )
            if resp.status_code != 200:
                return []
            tracks = (
                resp.json()
                .get("response", {})
                .get("result", {})
                .get("trackResult", {})
                .get("tracks", [])
            )
        except Exception:
            return []

        out: list[SearchCandidate] = []
        for t in tracks[:12]:
            if not isinstance(t, dict):
                continue
            if not (t.get("hasLyric") or t.get("hasSyncLyric")):
                continue
            tid = str(t.get("trackId") or "")
            if not tid:
                continue
            artists = [str(a.get("artistName") or "") for a in t.get("artists", []) if a.get("artistName")]
            album_name = str(t.get("album", {}).get("albumTitle") or "")
            out.append(
                SearchCandidate(
                    provider="VIBE",
                    track_name=str(t.get("trackTitle") or ""),
                    artist_name=", ".join(artists),
                    artist_aliases=artists,
                    album_name=album_name,
                    duration=_parse_play_time(str(t.get("playTime") or "")),
                    has_synced=bool(t.get("hasSyncLyric")),
                    track_id=tid,
                    query_matched_by_provider=True,
                )
            )
        return out

    def _fetch_vibe_lyrics(self, cand: SearchCandidate) -> Optional[LyricsResult]:
        if not cand.track_id:
            return None
        sess = self._new_session()
        try:
            resp = sess.get(
                f"{VIBE_BASE}/lyric/{cand.track_id}",
                headers={"Accept": "application/json"},
                timeout=self._timeout,
            )
            if resp.status_code != 200:
                return None
            lyric_obj = resp.json().get("response", {}).get("result", {}).get("lyric", {})
            raw_lyric = str(lyric_obj.get("lyric") or "").strip()
            if not raw_lyric:
                return None
            is_sync = bool(lyric_obj.get("isSyncLyric"))
            synced_lines = parse_vibe_sync_lyric(raw_lyric) if is_sync else []
            plain = "\n".join(ln.text for ln in synced_lines) if synced_lines else raw_lyric
            res = LyricsResult(
                track_name=cand.track_name,
                artist_name=cand.artist_name,
                album_name=cand.album_name,
                duration=cand.duration,
                synced_lines=synced_lines,
                plain_lyrics=plain,
                source="Naver VIBE",
            )
            return res if res.has_lyrics else None
        except Exception:
            return None

    def _search_flo(self, query: str) -> list[SearchCandidate]:
        query = query.strip()
        if not query:
            return []
        sess = self._new_session()
        try:
            resp = sess.get(
                f"{FLO_BASE}/search/v2/search/integration",
                params={
                    "keyword": query,
                    "searchType": "TRACK",
                    "sortType": "ACCURACY",
                    "size": 10,
                    "page": 1,
                },
                headers={"Accept": "application/json"},
                timeout=self._timeout,
            )
            if resp.status_code != 200:
                return []
            blocks = resp.json().get("data", {}).get("list") or []
        except Exception:
            return []

        out: list[SearchCandidate] = []
        seen_ids: set[str] = set()
        for blk in blocks:
            if not isinstance(blk, dict) or blk.get("type") not in ("TRACK", None):
                continue
            for item in (blk.get("list") or [])[:10]:
                if not isinstance(item, dict):
                    continue
                tid = str(item.get("id") or "")
                tname = str(item.get("name") or "").strip()
                if not tid or not tname or tid in seen_ids:
                    continue
                seen_ids.add(tid)
                artists = [
                    str(a.get("name") or "").strip()
                    for a in (item.get("artistList") or [])
                    if a.get("name")
                ]
                album_name = str((item.get("album") or {}).get("title") or "").strip()
                dur = _parse_play_time(str(item.get("playTime") or ""))
                out.append(
                    SearchCandidate(
                        provider="FLO",
                        track_name=tname,
                        artist_name=", ".join(artists),
                        artist_aliases=artists,
                        album_name=album_name,
                        duration=dur,
                        has_synced=False,
                        track_id=tid,
                        query_matched_by_provider=True,
                    )
                )
        return out

    def _fetch_flo_lyrics(self, cand: SearchCandidate) -> Optional[LyricsResult]:
        if not cand.track_id:
            return None
        sess = self._new_session()
        try:
            resp = sess.get(
                f"{FLO_BASE}/meta/v1/track/{cand.track_id}",
                headers={"Accept": "application/json"},
                timeout=self._timeout,
            )
            if resp.status_code != 200:
                return None
            td = resp.json().get("data") or {}
            raw_lyrics = str(td.get("lyrics") or "").strip()
            if not raw_lyrics:
                return None
            return LyricsResult(
                track_name=cand.track_name,
                artist_name=cand.artist_name,
                album_name=cand.album_name or str((td.get("album") or {}).get("title") or ""),
                duration=cand.duration or _parse_play_time(str(td.get("playTime") or "")),
                synced_lines=[],
                plain_lyrics=raw_lyrics,
                source="FLO",
            )
        except Exception:
            return None

    def _search_netease(self, query: str) -> list[SearchCandidate]:
        query = query.strip()
        if not query:
            return []
        sess = self._new_session()
        try:
            resp = sess.post(
                f"{NETEASE_BASE}/cloudsearch/pc",
                data={"s": query, "type": 1, "limit": 12},
                headers={
                    "Referer": "https://music.163.com/",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                timeout=self._timeout,
            )
            if resp.status_code != 200:
                return []
            songs = resp.json().get("result", {}).get("songs", [])
        except Exception:
            return []

        out: list[SearchCandidate] = []
        for sg in songs[:12]:
            if not isinstance(sg, dict):
                continue
            sid = str(sg.get("id") or "")
            if not sid:
                continue
            primary_names: list[str] = []
            aliases: list[str] = []
            for a in sg.get("ar", []):
                name = str(a.get("name") or "").strip()
                if name:
                    primary_names.append(name)
                    aliases.append(name)
                for extra in (a.get("tns") or []) + (a.get("alias") or []):
                    ex = str(extra or "").strip()
                    if ex:
                        aliases.append(ex)
            title_aliases: list[str] = []
            for extra_t in (sg.get("tns") or []) + (sg.get("alia") or []):
                et = str(extra_t or "").strip()
                if et:
                    title_aliases.append(et)
            album_name = str(sg.get("al", {}).get("name") or "")
            dur_ms = float(sg.get("dt") or 0.0)
            out.append(
                SearchCandidate(
                    provider="NetEase",
                    track_name=str(sg.get("name") or ""),
                    artist_name=", ".join(primary_names),
                    artist_aliases=aliases,
                    title_aliases=title_aliases,
                    album_name=album_name,
                    duration=dur_ms / 1000.0 if dur_ms > 0 else 0.0,
                    has_synced=True,
                    track_id=sid,
                )
            )
        return out

    def _fetch_netease_lyrics(self, cand: SearchCandidate) -> Optional[LyricsResult]:
        if not cand.track_id:
            return None
        sess = self._new_session()
        try:
            resp = sess.get(
                f"{NETEASE_BASE}/song/lyric",
                params={"id": cand.track_id, "lv": 1, "tv": -1},
                headers={"Referer": "https://music.163.com/"},
                timeout=self._timeout,
            )
            if resp.status_code != 200:
                return None
            payload = resp.json()
            if payload.get("nolyric"):
                return LyricsResult(
                    track_name=cand.track_name,
                    artist_name=cand.artist_name,
                    album_name=cand.album_name,
                    duration=cand.duration,
                    instrumental=True,
                    source="NetEase",
                )
            raw_lrc = str(payload.get("lrc", {}).get("lyric") or "").strip()
            if not raw_lrc:
                return None
            synced_lines = parse_lrc(raw_lrc, strip_credits=True)
            plain = "\n".join(ln.text for ln in synced_lines) if synced_lines else raw_lrc
            res = LyricsResult(
                track_name=cand.track_name,
                artist_name=cand.artist_name,
                album_name=cand.album_name,
                duration=cand.duration,
                synced_lines=synced_lines,
                plain_lyrics=plain,
                source="NetEase",
            )
            return res if res.has_lyrics else None
        except Exception:
            return None

    def _search_genius(self, query: str) -> list[SearchCandidate]:
        query = query.strip()
        if not query:
            return []
        sess = self._new_session()
        try:
            resp = sess.get(
                f"{GENIUS_BASE}/api/search/multi",
                params={"q": query},
                timeout=self._timeout,
            )
            if resp.status_code != 200:
                return []
            sections = resp.json().get("response", {}).get("sections", [])
        except Exception:
            return []

        out: list[SearchCandidate] = []
        seen_urls: set[str] = set()
        for sec in sections:
            if sec.get("type") not in ("top_hit", "song"):
                continue
            for hit in sec.get("hits", []):
                if hit.get("type") != "song":
                    continue
                res = hit.get("result", {})
                url = str(res.get("url") or "")
                title = str(res.get("title") or "")
                artists = str(res.get("artist_names") or "")
                if not url or not title or url in seen_urls:
                    continue
                seen_urls.add(url)
                out.append(
                    SearchCandidate(
                        provider="Genius",
                        track_name=title,
                        artist_name=artists,
                        artist_aliases=[artists],
                        has_synced=False,
                        url=url,
                    )
                )
        return out[:8]

    def _fetch_genius_lyrics(self, cand: SearchCandidate) -> Optional[LyricsResult]:
        if not cand.url:
            return None
        sess = self._new_session()
        try:
            resp = sess.get(cand.url, timeout=self._timeout)
            if resp.status_code != 200:
                return None
            parser = _GeniusLyricsParser()
            parser.feed(resp.text)
            plain = parser.get_lyrics()
            if not plain:
                return None
            return LyricsResult(
                track_name=cand.track_name,
                artist_name=cand.artist_name,
                album_name=cand.album_name,
                duration=cand.duration,
                synced_lines=[],
                plain_lyrics=plain,
                source="Genius",
            )
        except Exception:
            return None

    def resolve_candidate(self, cand: SearchCandidate) -> Optional[LyricsResult]:
        if cand.preloaded_result is not None:
            return cand.preloaded_result
        if cand.provider == "VIBE":
            return self._fetch_vibe_lyrics(cand)
        if cand.provider == "NetEase":
            return self._fetch_netease_lyrics(cand)
        if cand.provider == "FLO":
            return self._fetch_flo_lyrics(cand)
        if cand.provider == "Genius":
            return self._fetch_genius_lyrics(cand)
        if cand.provider == "LRCLIB" and cand.track_id:
            sess = self._new_session(LRCLIB_UA)
            try:
                resp = sess.get(f"{LRCLIB_BASE}/get/{cand.track_id}", timeout=self._timeout)
                if resp.status_code == 200 and isinstance(resp.json(), dict):
                    return _lrclib_item_to_result(resp.json(), source="LRCLIB")
            except Exception:
                pass
        return None

    def fetch(self, track: TrackQuery, bypass_cache: bool = False) -> Optional[LyricsResult]:
        if not bypass_cache:
            cached = load_cached_lyrics(track.track_key)
            if cached is not None and cached.has_lyrics:
                return cached

        title = track.title.strip()
        artist = track.artist.strip()
        album = track.album.strip()
        parsed_title, parsed_artist = extract_artist_title_from_media(title, artist)
        cleaned_t = parsed_title or clean_title(title)
        prim_a = parsed_artist or primary_artist(clean_channel_artist(artist) or artist)

        query = f"{prim_a} {cleaned_t}".strip() if prim_a else cleaned_t
        if not query:
            return None

        all_candidates: list[SearchCandidate] = []
        flo_candidates: list[SearchCandidate] = []

        spaced_artist = split_camel_case(prim_a) if prim_a else ""
        has_camel_artist = bool(spaced_artist and spaced_artist != prim_a)
        spaced_query = f"{spaced_artist} {cleaned_t}".strip() if has_camel_artist else ""

        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {
                pool.submit(self._search_vibe, query): "VIBE",
                pool.submit(self._search_netease, query): "NetEase",
                pool.submit(self._search_flo, query): "FLO",
                pool.submit(self._search_lrclib, cleaned_t, prim_a, album, track.duration): "LRCLIB",
            }
            if spaced_query:
                futs[pool.submit(self._search_vibe, spaced_query)] = "VIBE_SPACED"
                futs[pool.submit(self._search_genius, spaced_query)] = "GENIUS_SPACED"
            if " - " in title and not clean_channel_artist(artist):
                parts = re.split(r"\s+[-–—]\s+", clean_title(title), maxsplit=1)
                if len(parts) == 2 and parts[0] and parts[1]:
                    alt_q = f"{parts[1]} {parts[0]}"
                    futs[pool.submit(self._search_vibe, alt_q)] = "VIBE_ALT"

            for fut in as_completed(futs):
                tag = futs[fut]
                try:
                    res_list = fut.result()
                except Exception:
                    res_list = []
                all_candidates.extend(res_list)
                if tag == "FLO":
                    flo_candidates.extend(res_list)

        discovered_artists: set[str] = set()
        for fc in flo_candidates:
            if _INST_MARKER_RE.search(fc.track_name) and not _INST_MARKER_RE.search(cleaned_t):
                continue
            if _best_title_similarity(cleaned_t, fc.track_name, fc.title_aliases) >= 0.85:
                for alias in [fc.artist_name] + fc.artist_aliases:
                    a_clean = primary_artist(alias)
                    if a_clean and _normalize_text(a_clean) != _normalize_text(prim_a):
                        discovered_artists.add(a_clean)

        for gc in all_candidates:
            if gc.provider != "Genius":
                continue
            if _best_title_similarity(cleaned_t, gc.track_name, gc.title_aliases) >= 0.80:
                for ko_alias in _extract_hangul_aliases_from_artist(gc.artist_name):
                    if _normalize_text(ko_alias) != _normalize_text(prim_a):
                        discovered_artists.add(ko_alias)

        if discovered_artists:
            with ThreadPoolExecutor(max_workers=4) as pool:
                extra_futs = []
                for da in list(discovered_artists)[:2]:
                    extra_q = f"{da} {cleaned_t}"
                    extra_futs.append(pool.submit(self._search_vibe, extra_q))
                    extra_futs.append(pool.submit(self._search_netease, extra_q))
                    extra_futs.append(pool.submit(self._search_flo, extra_q))
                for fut in as_completed(extra_futs):
                    try:
                        extra_items = fut.result()
                        for item in extra_items:
                            item.artist_aliases = list(item.artist_aliases) + ([prim_a] if prim_a else [])
                            item.query_matched_by_provider = True
                        all_candidates.extend(extra_items)
                    except Exception:
                        pass

        target_featured = extract_featured_artists(title)

        def _rank_candidates(cands: list[SearchCandidate]) -> list[tuple[float, SearchCandidate]]:
            out_scored: list[tuple[float, SearchCandidate]] = []
            for c in cands:
                sc = score_candidate(
                    c,
                    cleaned_t,
                    prim_a or artist,
                    album,
                    track.duration,
                    target_featured=target_featured,
                )
                if sc >= 65.0:
                    out_scored.append((sc, c))
            out_scored.sort(key=lambda pair: pair[0], reverse=True)
            return out_scored

        scored = _rank_candidates(all_candidates)

        if not scored and cleaned_t:
            fallback_queries: list[str] = []
            featured = extract_featured_artists(title)
            if prim_a and featured:
                fallback_queries.append(f"{prim_a} {featured[0]}".strip())
            if prim_a and album and _normalize_text(prim_a) != _normalize_text(album):
                fallback_queries.append(f"{prim_a} {album}".strip())
            elif prim_a and track.duration > 10.0:
                fallback_queries.append(prim_a)
            if album and _normalize_text(album) != _normalize_text(prim_a):
                fallback_queries.append(f"{album} {cleaned_t}".strip())
            if len(cleaned_t) >= 3:
                fallback_queries.append(cleaned_t)

            dedup_fb: list[str] = []
            seen_fb: set[str] = set()
            for fq in fallback_queries:
                k = _normalize_text(fq)
                if k and k not in seen_fb and k != _normalize_text(query):
                    seen_fb.add(k)
                    dedup_fb.append(fq)

            with ThreadPoolExecutor(max_workers=6) as pool:
                fb_futs = []
                for fq in dedup_fb[:4]:
                    fb_futs.append(pool.submit(self._search_vibe, fq))
                    fb_futs.append(pool.submit(self._search_flo, fq))
                    fb_futs.append(pool.submit(self._search_netease, fq))
                if not spaced_query:
                    fb_futs.append(pool.submit(self._search_genius, query))
                itunes_fut = pool.submit(
                    self._lookup_itunes_aliases, cleaned_t, prim_a or artist, album, track.duration
                )

                for fut in as_completed(fb_futs):
                    try:
                        items = fut.result()
                        for it in items:
                            it.query_matched_by_provider = False
                        all_candidates.extend(items)
                    except Exception:
                        pass

                try:
                    itunes_aliases = itunes_fut.result()
                except Exception:
                    itunes_aliases = []

            bridge_pairs: list[tuple[str, str]] = list(itunes_aliases)
            for gc in all_candidates:
                if gc.provider == "Genius" and _best_title_similarity(cleaned_t, gc.track_name, gc.title_aliases) >= 0.80:
                    for ka in _extract_hangul_aliases_from_artist(gc.artist_name):
                        bridge_pairs.append((ka, cleaned_t))

            if bridge_pairs:
                all_candidates.extend(
                    self._search_by_alias_pairs(bridge_pairs, prim_a or artist, cleaned_t)
                )

            scored = _rank_candidates(all_candidates)

        if not scored and cleaned_t and self._gemini_api_key and self._gemini_model:
            ai_aliases = resolve_search_aliases_with_gemini(
                api_key=self._gemini_api_key,
                model=self._gemini_model,
                title=cleaned_t,
                artist=prim_a or artist,
                album=album,
            )
            if ai_aliases:
                all_candidates.extend(
                    self._search_by_alias_pairs(ai_aliases, prim_a or artist, cleaned_t)
                )
                scored = _rank_candidates(all_candidates)

        best_plain: Optional[LyricsResult] = None
        for _, cand in scored[:8]:
            res = self.resolve_candidate(cand)
            if res is None or not res.has_lyrics:
                continue
            if res.is_synced or res.instrumental:
                save_cached_lyrics(track.track_key, res)
                return res
            if best_plain is None:
                best_plain = res

        if best_plain is not None:
            save_cached_lyrics(track.track_key, best_plain)
            return best_plain

        genius_cands = [c for c in all_candidates if c.provider == "Genius"]
        if not genius_cands:
            genius_cands = self._search_genius(spaced_query or query)
        g_scored: list[tuple[float, SearchCandidate]] = []
        for cand in genius_cands:
            sc = score_candidate(cand, cleaned_t, prim_a or artist, album, 0.0)
            if sc >= 62.0:
                g_scored.append((sc, cand))
        g_scored.sort(key=lambda pair: pair[0], reverse=True)

        for _, cand in g_scored[:2]:
            res = self.resolve_candidate(cand)
            if res is not None and res.has_lyrics:
                save_cached_lyrics(track.track_key, res)
                return res

        return None

    def search_manual_candidates(self, query: str) -> list[SearchCandidate]:
        raw_query = query.strip()
        if not raw_query:
            return []

        query = clean_title(raw_query)
        query = re.sub(r"\s+[-–—]\s+", " ", query).strip() or raw_query
        spaced_query = split_camel_case(query)
        has_camel = bool(spaced_query and spaced_query != query)

        results: list[SearchCandidate] = []
        vibe_hits: list[SearchCandidate] = []
        flo_hits: list[SearchCandidate] = []
        netease_hits: list[SearchCandidate] = []
        genius_hits: list[SearchCandidate] = []

        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {
                pool.submit(self._search_vibe, query): "VIBE",
                pool.submit(self._search_netease, query): "NetEase",
                pool.submit(self._search_flo, query): "FLO",
                pool.submit(self._search_lrclib, query, ""): "LRCLIB",
                pool.submit(self._search_genius, spaced_query if has_camel else query): "Genius",
            }
            if has_camel:
                futs[pool.submit(self._search_vibe, spaced_query)] = "VIBE_SPACED"
                futs[pool.submit(self._search_flo, spaced_query)] = "FLO_SPACED"

            for fut in as_completed(futs):
                tag = futs[fut]
                try:
                    items = fut.result()
                except Exception:
                    items = []
                results.extend(items)
                if tag.startswith("VIBE"):
                    vibe_hits.extend(items)
                elif tag.startswith("FLO"):
                    flo_hits.extend(items)
                elif tag == "NetEase":
                    netease_hits.extend(items)
                elif tag == "Genius":
                    genius_hits.extend(items)

        bridge_queries: list[str] = []
        if genius_hits and not vibe_hits:
            for gh in genius_hits[:2]:
                for ko_name in _extract_hangul_aliases_from_artist(gh.artist_name):
                    bq = f"{ko_name} {clean_title(gh.track_name)}".strip()
                    if bq and bq not in bridge_queries:
                        bridge_queries.append(bq)

        bridge_source = (
            flo_hits[0]
            if flo_hits
            else (netease_hits[0] if (not vibe_hits and not bridge_queries and netease_hits) else None)
        )
        if bridge_source and bridge_source.artist_name and bridge_source.track_name:
            alias_q = f"{primary_artist(bridge_source.artist_name)} {clean_title(bridge_source.track_name)}".strip()
            if alias_q and _normalize_text(alias_q) != _normalize_text(query) and alias_q not in bridge_queries:
                bridge_queries.append(alias_q)

        if not vibe_hits and not flo_hits:
            tokens = query.split()
            if len(tokens) >= 2 and len(tokens[0]) >= 2 and tokens[0] not in bridge_queries:
                bridge_queries.insert(0, tokens[0])
            if not bridge_queries:
                for it_artist, it_title in self._lookup_itunes_aliases(query, "")[:2]:
                    bq = f"{it_artist} {it_title}".strip()
                    if bq and bq not in bridge_queries:
                        bridge_queries.append(bq)

        if bridge_queries:
            with ThreadPoolExecutor(max_workers=4) as pool:
                bfuts = []
                for bq in bridge_queries[:2]:
                    bfuts.append(pool.submit(self._search_vibe, bq))
                    bfuts.append(pool.submit(self._search_netease, bq))
                    bfuts.append(pool.submit(self._search_flo, bq))
                for fut in as_completed(bfuts):
                    try:
                        results.extend(fut.result())
                    except Exception:
                        pass

        seen: set[str] = set()
        unique: list[SearchCandidate] = []
        for cand in results:
            key = f"{cand.provider}::{cand.track_id or cand.url or cand.track_name}::{cand.artist_name}"
            if key in seen:
                continue
            seen.add(key)
            unique.append(cand)

        def _sort_key(c: SearchCandidate) -> tuple[int, int, float]:
            is_inst = 1 if _INST_MARKER_RE.search(c.track_name) else 0
            q_sim = max(
                _similarity(query, f"{c.artist_name} {c.track_name}"),
                _similarity(query, c.track_name),
            )
            return (is_inst, 0 if c.has_synced else 1, -q_sim)

        unique.sort(key=_sort_key)
        return unique[:40]
