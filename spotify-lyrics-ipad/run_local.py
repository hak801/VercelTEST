from __future__ import annotations

import socket
from pathlib import Path

import uvicorn

from api.icon_gen import generate_app_icon_png

ROOT = Path(__file__).resolve().parent
ICONS_DIR = ROOT / "public" / "icons"


def ensure_static_icons() -> None:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    targets = {
        "apple-touch-icon.png": 180,
        "icon-192.png": 192,
        "icon-512.png": 512,
    }
    for filename, size in targets.items():
        path = ICONS_DIR / filename
        if not path.exists():
            path.write_bytes(generate_app_icon_png(size))


def get_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    ensure_static_icons()
    lan_ip = get_lan_ip()
    port = 8000
    print("=" * 62)
    print(" Spotify 자동 가사 뷰어 (iPadOS Edition) 로컬 테스트 서버")
    print(f" - PC 브라우저 접속:   http://127.0.0.1:{port}")
    print(f" - 같은 Wi-Fi 아이패드: http://{lan_ip}:{port}")
    print("   (※ 정식 Spotify OAuth 로그인은 HTTPS 무료 배포 주소를 권장합니다)")
    print("=" * 62)
    uvicorn.run("api.index:app", host="0.0.0.0", port=port, reload=False)
