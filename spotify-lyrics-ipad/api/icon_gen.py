from __future__ import annotations

import base64
import html
import math
import struct
import uuid
import zlib


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def generate_app_icon_png(size: int = 180) -> bytes:
    """
    Generate a crisp dark + Spotify-green app icon PNG in pure Python (zero Pillow dependency).
    Features a #121212 rounded-square background, subtle green glow, and 3 lyric/audio bars.
    """
    w = h = max(32, int(size))
    rows = bytearray()

    cx = (w - 1) / 2.0
    cy = (h - 1) / 2.0
    radius = w * 0.22
    half = w / 2.0

    # Three equalizer / lyric bars (x_center, y_top, y_bottom, bar_half_width)
    bar_w = w * 0.068
    bars = [
        (w * 0.31, h * 0.36, h * 0.70, bar_w),
        (w * 0.50, h * 0.25, h * 0.75, bar_w),
        (w * 0.69, h * 0.42, h * 0.68, bar_w),
    ]

    def _capsule_sdf(px: float, py: float, bx: float, y0: float, y1: float, r: float) -> float:
        clamped_y = min(max(py, y0), y1)
        return math.hypot(px - bx, py - clamped_y) - r

    def _rounded_rect_sdf(px: float, py: float, hw: float, hh: float, r: float) -> float:
        qx = abs(px - cx) - (hw - r)
        qy = abs(py - cy) - (hh - r)
        outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
        inside = min(max(qx, qy), 0.0)
        return outside + inside - r

    for y in range(h):
        rows.append(0)  # PNG filter type 0 (None)
        for x in range(w):
            # Subtle radial glow near center
            dist_center = math.hypot(x - cx, y - cy) / (w * 0.65)
            glow = max(0.0, 1.0 - dist_center)
            bg_r = int(18 + glow * 8)
            bg_g = int(18 + glow * 34)
            bg_b = int(18 + glow * 16)

            # Outer subtle ring
            ring_d = abs(math.hypot(x - cx, y - cy) - w * 0.39) - (w * 0.014)
            if ring_d < 1.0:
                t = max(0.0, min(1.0, 0.5 - ring_d)) * 0.28
                bg_r = int(bg_r * (1 - t) + 29 * t)
                bg_g = int(bg_g * (1 - t) + 185 * t)
                bg_b = int(bg_b * (1 - t) + 84 * t)

            # Foreground Spotify-green bars (#1ED760 -> #1DB954 vertical gradient)
            min_bar_d = min(_capsule_sdf(x, y, bx, y0, y1, bw) for bx, y0, y1, bw in bars)
            if min_bar_d < 1.0:
                cov = max(0.0, min(1.0, 0.5 - min_bar_d))
                grad = y / max(1.0, float(h - 1))
                fg_r = int(30 * (1 - grad) + 25 * grad)
                fg_g = int(215 * (1 - grad) + 178 * grad)
                fg_b = int(96 * (1 - grad) + 80 * grad)
                r = int(bg_r * (1 - cov) + fg_r * cov)
                g = int(bg_g * (1 - cov) + fg_g * cov)
                b = int(bg_b * (1 - cov) + fg_b * cov)
            else:
                r, g, b = bg_r, bg_g, bg_b

            # Rounded outer corners (iPadOS masks icons too, keep full bleed or clean alpha)
            box_d = _rounded_rect_sdf(x, y, half, half, radius)
            alpha = int(max(0.0, min(1.0, 0.5 - box_d)) * 255)
            rows.extend((r, g, b, alpha))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)  # 8-bit RGBA
    compressed = zlib.compress(bytes(rows), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def build_mobileconfig_xml(
    app_url: str,
    label: str = "Spotify 가사",
    fullscreen: bool = True,
    removable: bool = True,
) -> bytes:
    """
    Build an Apple iOS/iPadOS Configuration Profile (.mobileconfig) containing a
    com.apple.webClip.managed payload so the web app installs onto the iPad Home Screen
    and launches fullscreen like a standalone native app.
    """
    clean_url = app_url.strip()
    clean_label = (label or "Spotify 가사").strip()[:28]

    # Deterministic UUIDs per URL so reinstalling updates the existing profile cleanly
    ns = uuid.UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c8")
    profile_uuid = str(uuid.uuid5(ns, f"spotify-lyrics-ipad-profile::{clean_url}")).upper()
    webclip_uuid = str(uuid.uuid5(ns, f"spotify-lyrics-ipad-webclip::{clean_url}")).upper()

    icon_b64 = base64.b64encode(generate_app_icon_png(180)).decode("ascii")
    # Wrap base64 lines neatly for plist readability
    wrapped_icon = "\n\t\t\t\t".join(
        icon_b64[i : i + 64] for i in range(0, len(icon_b64), 64)
    )

    esc_url = html.escape(clean_url, quote=True)
    esc_label = html.escape(clean_label, quote=True)
    fs_tag = "<true/>" if fullscreen else "<false/>"
    rem_tag = "<true/>" if removable else "<false/>"

    xml_text = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
\t<key>PayloadContent</key>
\t<array>
\t\t<dict>
\t\t\t<key>FullScreen</key>
\t\t\t{fs_tag}
\t\t\t<key>Icon</key>
\t\t\t<data>
\t\t\t\t{wrapped_icon}
\t\t\t</data>
\t\t\t<key>IgnoreManifestScope</key>
\t\t\t<false/>
\t\t\t<key>IsRemovable</key>
\t\t\t{rem_tag}
\t\t\t<key>Label</key>
\t\t\t<string>{esc_label}</string>
\t\t\t<key>PayloadDescription</key>
\t\t\t<string>아이패드 홈 화면에 Spotify 실시간 가사 뷰어 웹앱을 추가합니다.</string>
\t\t\t<key>PayloadDisplayName</key>
\t\t\t<string>{esc_label} 웹 클립</string>
\t\t\t<key>PayloadIdentifier</key>
\t\t\t<string>com.spotifylyrics.ipad.webclip.{webclip_uuid[:8].lower()}</string>
\t\t\t<key>PayloadType</key>
\t\t\t<string>com.apple.webClip.managed</string>
\t\t\t<key>PayloadUUID</key>
\t\t\t<string>{webclip_uuid}</string>
\t\t\t<key>PayloadVersion</key>
\t\t\t<integer>1</integer>
\t\t\t<key>Precomposed</key>
\t\t\t<true/>
\t\t\t<key>URL</key>
\t\t\t<string>{esc_url}</string>
\t\t</dict>
\t</array>
\t<key>PayloadDescription</key>
\t<string>iPadOS 홈 화면에서 전체 화면 독립 앱으로 실행되는 Spotify 실시간 싱크 가사 및 Gemini 번역 뷰어입니다.</string>
\t<key>PayloadDisplayName</key>
\t<string>Spotify 자동 가사 뷰어 (iPadOS)</string>
\t<key>PayloadIdentifier</key>
\t<string>com.spotifylyrics.ipad.profile.{profile_uuid[:8].lower()}</string>
\t<key>PayloadOrganization</key>
\t<string>Spotify Lyrics Viewer</string>
\t<key>PayloadRemovalDisallowed</key>
\t<false/>
\t<key>PayloadType</key>
\t<string>Configuration</string>
\t<key>PayloadUUID</key>
\t<string>{profile_uuid}</string>
\t<key>PayloadVersion</key>
\t<integer>1</integer>
</dict>
</plist>
"""
    return xml_text.encode("utf-8")
