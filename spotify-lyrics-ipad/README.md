# Spotify 자동 가사 뷰어 · iPadOS 프로파일 에디션

기존 Windows 데스크톱(`PySide6` + `WinRT SMTC`) 가사 뷰어의 핵심 멀티 가사 엔진(**Naver VIBE · NetEase · FLO · LRCLIB · Genius**)과 **Gemini 외국어 가사 번역**을 그대로 계승하여, **아이패드(iPadOS)에 `.mobileconfig` 프로파일로 설치해 네이티브 앱처럼 바로 사용할 수 있도록 설계한 웹앱 + 무료 서버리스 프로젝트**입니다.

---

## iPadOS 맞춤형 주요 기능

- **`.mobileconfig` 원탭 프로파일 설치**: 아이패드 Safari에서 `⬇ 프로파일 설치` 버튼을 누르면 전용 아이콘이 내장된 구성 프로파일을 즉시 내려받아, 주소창 없는 **전체 화면 독립 앱**으로 홈 화면에 설치합니다.
- **Spotify 실시간 곡·싱크 연동 (OAuth PKCE)**: 비밀키(Client Secret) 없이 무료 Spotify Client ID만으로 현재 재생 중인 곡, 앨범 커버, 재생 위치를 실시간 동기화하며 가사 줄을 터치해 구간 이동할 수 있습니다.
- **5개 가사 사이트 통합 검색 & 한/영 음차 매칭**: **Naver VIBE · NetEase(163) · FLO · LRCLIB · Genius** 및 iTunes 한/일 메타데이터 브리지를 병렬 검색해 국힙·인디·팝송·J-Pop 싱크 가사를 정확히 매칭합니다.
- **Gemini 외국어 가사 자동 번역**: 외국어 곡을 자동 판별해 원문 바로 아래 `(한국어 번역)`을 함께 표시합니다. (API 키와 번역 캐시는 서버가 아닌 아이패드 내부에만 안전하게 저장됩니다.)
- **iPadOS 전용 화면 모드 지원**:
  - **가로 스탠드 2단 뷰 / 세로 뷰 / Slide Over 멀티태스킹** 완벽 대응
  - **PiP(화면 속 화면) 미니 자막 모드**: 실시간 외곽선 자막을 캔버스 영상으로 송출해 필기 앱·사파리·게임 등 **다른 앱 위에 작은 플로팅 가사창**으로 띄워둘 수 있습니다.
  - **화면 켜짐 유지(Wake Lock)** 지원

---

## 1단계: 무료 클라우드 서버 배포 (PC 켜둘 필요 없음)

### 방법 A: Vercel 무료 배포 (가장 추천 · 슬립 지연 없음)

1. 이 폴더(`spotify-lyrics-ipad`)를 본인 **GitHub 저장소(Repository)**에 업로드합니다.
   - 또는 터미널에서 Vercel CLI로 바로 배포할 수도 있습니다: `npx vercel --prod`
2. [Vercel](https://vercel.com)에 GitHub 계정으로 무료 로그인한 뒤 **Add New... → Project**를 클릭합니다.
3. 업로드한 저장소를 선택하고 별도 설정 변경 없이 **Deploy**만 누르면 약 30초 만에 `https://프로젝트명.vercel.app` 무료 주소가 생성됩니다.

### 방법 B: Render.com 무료 배포

1. GitHub 저장소에 업로드한 뒤 [Render](https://render.com)에서 **New + → Blueprint** (또는 **Web Service**)를 선택합니다.
2. `render.yaml` 설정이 자동 인식되어 무료 Python 웹 서비스(`https://프로젝트명.onrender.com`)로 배포됩니다.

---

## 2단계: Spotify 무료 Client ID 등록 (최초 1회, 1분 소요)

1. 배포된 `https://...` 주소에 아이패드 **Safari**로 접속한 뒤 상단의 **Spotify 연결 필요** 버튼을 누릅니다.
2. 안내창에 표시된 **Redirect URI** (예: `https://프로젝트명.vercel.app/`) 옆의 **복사** 버튼을 누릅니다.
3. [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) 접속 → **Create app** 클릭:
   - **App name**: 아무 이름 (예: `iPad Lyrics`)
   - **Redirect URIs**: 복사한 주소를 붙여넣고 **Add** 클릭
   - **APIs used**: `Web API` 체크 후 **Save**
4. 생성된 앱의 **Settings**에서 **Client ID**를 복사해 앱의 `Spotify Client ID` 칸에 붙여넣습니다.

---

## 3단계: 아이패드 프로파일(`.mobileconfig`) 설치 및 실행

1. 아이패드 **Safari**에서 상단 우측의 **⬇ 프로파일 설치** 버튼을 누릅니다.
   - *(팁: 2단계에서 Client ID를 먼저 입력한 뒤 프로파일을 다운로드하면 홈 화면 앱에 Client ID가 자동 전달됩니다.)*
2. **"이 웹사이트가 구성 프로파일을 다운로드하려고 합니다"** 알림에서 **허용**을 탭합니다.
3. 아이패드 **설정(Settings)** 앱을 열면 왼쪽 상단에 **프로파일이 다운로드됨** 메뉴가 보입니다.
4. 해당 메뉴를 눌러 우측 상단 **설치(Install)**를 완료하면 아이패드 홈 화면에 **Spotify 가사** 앱 아이콘이 생성됩니다!
5. 홈 화면 아이콘을 실행해 **Spotify 로그인 연결**을 한 번 완료하면 이후 노래를 틀 때마다 자동으로 실시간 가사가 표시됩니다.

---

## 로컬 PC에서 먼저 테스트해보기

```powershell
pip install -r requirements.txt
python run_local.py
```
실행 후 `http://127.0.0.1:8000`에 접속하면 Spotify 연결 전에도 **🔍 가사 검색**과 **로컬 타이머 재생(`▶`)**, **Gemini 번역**, **PiP 자막**, **`.mobileconfig` 생성**을 즉시 확인할 수 있습니다.
