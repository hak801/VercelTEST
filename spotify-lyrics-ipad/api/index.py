from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from api.icon_gen import build_mobileconfig_xml, generate_app_icon_png
from api.lyrics_engine import LyricsFetcher, SearchCandidate, TrackQuery

ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"

app = FastAPI(
    title="Spotify 자동 가사 뷰어 (iPadOS API)",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


class FetchLyricsRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    artist: str = Field(default="", max_length=300)
    album: str = Field(default="", max_length=300)
    duration: float = Field(default=0.0, ge=0.0)
    bypass_cache: bool = False
    gemini_api_key: str = Field(default="", max_length=256)
    gemini_model: str = Field(default="", max_length=120)


class ResolveCandidateRequest(BaseModel):
    provider: str = Field(..., min_length=2, max_length=32)
    track_name: str = Field(default="", max_length=300)
    artist_name: str = Field(default="", max_length=300)
    album_name: str = Field(default="", max_length=300)
    duration: float = Field(default=0.0, ge=0.0)
    has_synced: bool = False
    track_id: str = Field(default="", max_length=200)
    url: str = Field(default="", max_length=600)


@lru_cache(maxsize=8)
def _cached_icon(size: int) -> bytes:
    return generate_app_icon_png(size)


def _infer_base_url(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
    )
    return f"{proto}://{host}".rstrip("/")


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    return {
        "ok": True,
        "platform": "iPadOS WebClip + FastAPI",
        "providers": ["VIBE", "NetEase", "FLO", "LRCLIB", "Genius"],
    }


@app.post("/api/lyrics/fetch")
def fetch_lyrics(payload: FetchLyricsRequest) -> dict[str, Any]:
    fetcher = LyricsFetcher(
        gemini_api_key=payload.gemini_api_key,
        gemini_model=payload.gemini_model,
    )
    track = TrackQuery(
        title=payload.title,
        artist=payload.artist,
        album=payload.album,
        duration=payload.duration,
    )
    result = fetcher.fetch(track, bypass_cache=payload.bypass_cache)
    return {
        "found": bool(result and result.has_lyrics),
        "lyrics": result.to_dict() if result else None,
    }


@app.get("/api/lyrics/search")
def search_lyrics(q: str = Query(..., min_length=1, max_length=300)) -> dict[str, Any]:
    fetcher = LyricsFetcher()
    candidates = fetcher.search_manual_candidates(q)
    return {
        "query": q,
        "count": len(candidates),
        "candidates": [c.to_dict() for c in candidates],
    }


@app.post("/api/lyrics/resolve")
def resolve_lyrics(payload: ResolveCandidateRequest) -> dict[str, Any]:
    fetcher = LyricsFetcher()
    cand = SearchCandidate(
        provider=payload.provider,
        track_name=payload.track_name,
        artist_name=payload.artist_name,
        album_name=payload.album_name,
        duration=payload.duration,
        has_synced=payload.has_synced,
        track_id=payload.track_id,
        url=payload.url,
    )
    result = fetcher.resolve_candidate(cand)
    if result is None or not result.has_lyrics:
        raise HTTPException(status_code=404, detail="선택한 후보의 가사를 불러오지 못했습니다.")
    return {
        "found": True,
        "lyrics": result.to_dict(),
    }


@app.get("/api/icon.png")
def get_icon_png(size: int = Query(default=180, ge=32, le=512)) -> Response:
    data = _cached_icon(size)
    return Response(
        content=data,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/profile.mobileconfig")
def download_mobileconfig(
    request: Request,
    url: Optional[str] = Query(default=None, max_length=500),
    label: str = Query(default="Spotify 가사", max_length=28),
    fullscreen: bool = Query(default=True),
) -> Response:
    target_url = (url or "").strip()
    if not target_url:
        target_url = f"{_infer_base_url(request)}/"
    if not (target_url.startswith("https://") or target_url.startswith("http://")):
        raise HTTPException(status_code=400, detail="유효한 http(s) URL이 필요합니다.")

    xml_bytes = build_mobileconfig_xml(
        app_url=target_url,
        label=label,
        fullscreen=fullscreen,
        removable=True,
    )
    return Response(
        content=xml_bytes,
        media_type="application/x-apple-aspen-config; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="Spotify-Lyrics-iPad.mobileconfig"',
            "Cache-Control": "no-store",
        },
    )


# Mount static frontend when running locally or on container hosts (Render/Railway/Fly).
# On Vercel, static assets inside public/ are served directly by Vercel's Edge CDN.
if PUBLIC_DIR.exists() and not os.environ.get("VERCEL"):
    app.mount("/", StaticFiles(directory=str(PUBLIC_DIR), html=True), name="static")
