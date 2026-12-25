(() => {
  "use strict";

  const GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models";
  const SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize";
  const SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token";
  const SPOTIFY_API_BASE = "https://api.spotify.com/v1";
  const SPOTIFY_SCOPES = [
    "user-read-currently-playing",
    "user-read-playback-state",
    "user-modify-playback-state",
  ].join(" ");

  const STORAGE_KEYS = {
    settings: "slv_ipad_settings_v1",
    tokens: "slv_ipad_spotify_tokens_v1",
    pkce: "slv_ipad_pkce_v1",
    lyricsPrefix: "slv_ipad_lyrics_v3::",
    transPrefix: "slv_ipad_trans_v1::",
  };

  const EXCLUDED_GEMINI_TOKENS = [
    "embedding",
    "aqa",
    "imagen",
    "veo",
    "tts",
    "audio",
    "robotics",
    "computer-use",
    "deep-research",
  ];

  // ==================== APPLICATION STATE ====================
  const defaultSettings = {
    spotifyClientId: "",
    fontSize: 22,
    pipLines: 2,
    syncOffset: 0.0,
    trackOffsets: {},
    geminiApiKey: "",
    geminiModel: "",
    autoTranslate: false,
    profileLabel: "Spotify 가사",
  };

  const state = {
    settings: loadJson(STORAGE_KEYS.settings, defaultSettings),
    tokens: loadJson(STORAGE_KEYS.tokens, null),
    track: null, // { id, title, artist, album, duration, coverUrl, trackKey }
    lyrics: null, // LyricsResult payload
    isPlaying: false,
    positionSec: 0,
    durationSec: 0,
    lastAnchorPos: 0,
    lastAnchorMono: performance.now(),
    manualTimerMode: false,
    activeLineIdx: -1,
    userScrollUntil: 0,
    isScrubbing: false,
    fetchReqId: 0,
    translateReqId: 0,
    pipActive: false,
    pipStreamInitialized: false,
    audioKeepAliveCtx: null,
    wakeLock: null,
    // Manual search dialog state
    searchReqId: 0,
    previewReqId: 0,
    allCandidates: [],
    activeProviderFilter: "전체",
    selectedCandIdx: -1,
    resolvedMap: {},
    activeSearchTab: "tabOnline",
  };

  // Merge defaults cleanly
  state.settings = { ...defaultSettings, ...state.settings };
  if (!state.settings.trackOffsets || typeof state.settings.trackOffsets !== "object") {
    state.settings.trackOffsets = {};
  }

  // ==================== DOM REFERENCES ====================
  const $ = (id) => document.getElementById(id);

  const dom = {
    ambientBg: $("ambientBg"),
    btnSpotifySetup: $("btnSpotifySetup"),
    statusText: $("statusText"),
    sourceBadge: $("sourceBadge"),
    transBadge: $("transBadge"),
    btnWakeLock: $("btnWakeLock"),
    btnTranslateToggle: $("btnTranslateToggle"),
    btnTranslateSettings: $("btnTranslateSettings"),
    btnManualSearch: $("btnManualSearch"),
    btnRefreshLyrics: $("btnRefreshLyrics"),
    btnPipToggle: $("btnPipToggle"),
    btnProfileModal: $("btnProfileModal"),
    coverPlaceholder: $("coverPlaceholder"),
    coverImg: $("coverImg"),
    trackTitle: $("trackTitle"),
    trackArtist: $("trackArtist"),
    seekSlider: $("seekSlider"),
    timeCurrent: $("timeCurrent"),
    timeTotal: $("timeTotal"),
    btnPrev: $("btnPrev"),
    btnPlayPause: $("btnPlayPause"),
    iconPlay: $("iconPlay"),
    iconPause: $("iconPause"),
    btnNext: $("btnNext"),
    btnSyncMinus: $("btnSyncMinus"),
    btnSyncReset: $("btnSyncReset"),
    btnSyncPlus: $("btnSyncPlus"),
    btnFontMinus: $("btnFontMinus"),
    btnFontPlus: $("btnFontPlus"),
    btnPipLines: $("btnPipLines"),
    lyricsScroll: $("lyricsScroll"),
    emptyState: $("emptyState"),
    emptyTitle: $("emptyTitle"),
    emptyDesc: $("emptyDesc"),
    btnEmptySpotify: $("btnEmptySpotify"),
    btnEmptySearch: $("btnEmptySearch"),
    loadingState: $("loadingState"),
    lyricsContainer: $("lyricsContainer"),
    pipCanvas: $("pipCanvas"),
    pipVideo: $("pipVideo"),
    toast: $("toast"),
    // Spotify Modal
    modalSpotify: $("modalSpotify"),
    inputRedirectUri: $("inputRedirectUri"),
    btnCopyRedirect: $("btnCopyRedirect"),
    inputSpotifyClientId: $("inputSpotifyClientId"),
    spotifyAuthStatus: $("spotifyAuthStatus"),
    inputTokenPaste: $("inputTokenPaste"),
    btnApplyTokenPaste: $("btnApplyTokenPaste"),
    btnSpotifyLogout: $("btnSpotifyLogout"),
    btnSpotifyLogin: $("btnSpotifyLogin"),
    // Profile Modal
    modalProfile: $("modalProfile"),
    inputProfileLabel: $("inputProfileLabel"),
    btnDownloadProfile: $("btnDownloadProfile"),
    // Gemini Modal
    modalGemini: $("modalGemini"),
    inputGeminiKey: $("inputGeminiKey"),
    btnLoadGeminiModels: $("btnLoadGeminiModels"),
    selectGeminiModel: $("selectGeminiModel"),
    btnTestGemini: $("btnTestGemini"),
    chkAutoTranslate: $("chkAutoTranslate"),
    geminiStatusMsg: $("geminiStatusMsg"),
    btnClearTransCache: $("btnClearTransCache"),
    btnSaveGemini: $("btnSaveGemini"),
    // Manual Search Modal
    modalSearch: $("modalSearch"),
    inputManualQuery: $("inputManualQuery"),
    btnRunSearch: $("btnRunSearch"),
    providerFilterRow: $("providerFilterRow"),
    searchResultsList: $("searchResultsList"),
    searchPreviewPane: $("searchPreviewPane"),
    inputCustomTitle: $("inputCustomTitle"),
    inputCustomArtist: $("inputCustomArtist"),
    textareaCustomLyrics: $("textareaCustomLyrics"),
    btnDeleteSavedLyrics: $("btnDeleteSavedLyrics"),
    btnApplySelectedLyrics: $("btnApplySelectedLyrics"),
    // Handoff Modal
    modalHandoff: $("modalHandoff"),
    btnCopyHandoffCode: $("btnCopyHandoffCode"),
  };

  // ==================== STORAGE & UTILITIES ====================
  function loadJson(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  }

  function saveJson(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      // Ignore quota errors
    }
  }

  function saveSettings() {
    saveJson(STORAGE_KEYS.settings, state.settings);
  }

  function isStandaloneApp() {
    return (
      window.navigator.standalone === true ||
      window.matchMedia("(display-mode: standalone)").matches
    );
  }

  function getRedirectUri() {
    return `${window.location.origin}/`;
  }

  function formatTime(sec) {
    if (!Number.isFinite(sec) || sec < 0) sec = 0;
    const total = Math.floor(sec);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m}:${s < 10 ? "0" : ""}${s}`;
  }

  function makeTrackKey(artist, title) {
    return `${(artist || "").trim().toLowerCase()}::${(title || "").trim().toLowerCase()}`;
  }

  let toastTimer = null;
  function showToast(msg, durationMs = 2600) {
    dom.toast.textContent = msg;
    dom.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => dom.toast.classList.add("hidden"), durationMs);
  }

  function getCurrentOffset() {
    if (state.track && state.track.trackKey) {
      const saved = state.settings.trackOffsets[state.track.trackKey];
      if (typeof saved === "number") return saved;
    }
    return state.settings.syncOffset || 0.0;
  }

  function setCurrentOffset(val) {
    const rounded = Math.round(val * 100) / 100;
    if (state.track && state.track.trackKey) {
      const map = state.settings.trackOffsets;
      if (Math.abs(rounded) < 1e-4) {
        delete map[state.track.trackKey];
      } else {
        const keys = Object.keys(map);
        if (keys.length >= 200 && !(state.track.trackKey in map)) {
          delete map[keys[0]];
        }
        map[state.track.trackKey] = rounded;
      }
    } else {
      state.settings.syncOffset = rounded;
    }
    saveSettings();
    updateOffsetDisplay();
    syncActiveLine(true);
  }

  function updateOffsetDisplay() {
    const off = getCurrentOffset();
    const sign = off > 0 ? "+" : "";
    dom.btnSyncReset.textContent = `${sign}${off.toFixed(1)}s`;
  }

  function applyFontSize() {
    document.documentElement.style.setProperty(
      "--lyric-font-size",
      `${state.settings.fontSize}px`
    );
  }

  function openModal(id) {
    $(id)?.classList.remove("hidden");
  }

  function closeModal(id) {
    $(id)?.classList.add("hidden");
  }

  // ==================== LRC PARSER (FOR CUSTOM INPUT) ====================
  function parseLrcClient(lrcText) {
    if (!lrcText || !lrcText.trim()) return [];
    const tsRe = /\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]/g;
    const offsetRe = /^\[offset:([+-]?\d+)\]$/i;
    const metaRe = /^\[(ti|ar|al|au|length|by|re|ve):.*\]$/i;
    const inlineRe = /<\d{1,2}:\d{2}(?:[.:]\d{1,3})?>/g;

    let offsetSec = 0;
    const entries = [];

    for (const raw of lrcText.split(/\r?\n/)) {
      const line = raw.trim();
      if (!line) continue;
      const om = line.match(offsetRe);
      if (om) {
        offsetSec = parseInt(om[1], 10) / 1000;
        continue;
      }
      if (metaRe.test(line)) continue;

      const matches = [...line.matchAll(tsRe)];
      if (!matches.length) continue;

      const text = line.replace(tsRe, "").replace(inlineRe, "").trim();
      for (const m of matches) {
        const min = parseInt(m[1], 10);
        const sec = parseInt(m[2], 10);
        const fracStr = m[3];
        let frac = 0;
        if (fracStr) {
          if (fracStr.length === 1) frac = parseInt(fracStr, 10) / 10;
          else if (fracStr.length === 2) frac = parseInt(fracStr, 10) / 100;
          else frac = parseInt(fracStr.slice(0, 3), 10) / 1000;
        }
        const t = Math.max(0, min * 60 + sec + frac - offsetSec);
        entries.push({ time: t, text, translation: "" });
      }
    }

    entries.sort((a, b) => a.time - b.time);
    return entries;
  }

  // ==================== LOCAL LYRICS CACHE ====================
  function loadCachedLyricsLocal(trackKey) {
    if (!trackKey) return null;
    return loadJson(STORAGE_KEYS.lyricsPrefix + trackKey, null);
  }

  function saveCachedLyricsLocal(trackKey, lyrics) {
    if (!trackKey || !lyrics) return;
    saveJson(STORAGE_KEYS.lyricsPrefix + trackKey, lyrics);
  }

  function deleteCachedLyricsLocal(trackKey) {
    if (!trackKey) return;
    try {
      localStorage.removeItem(STORAGE_KEYS.lyricsPrefix + trackKey);
    } catch {}
  }

  // ==================== SPOTIFY OAUTH 2.0 PKCE ====================
  function base64UrlEncodeBytes(bytes) {
    let bin = "";
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function encodeStateObj(obj) {
    const bytes = new TextEncoder().encode(JSON.stringify(obj));
    return base64UrlEncodeBytes(bytes);
  }

  function decodeStateObj(str) {
    try {
      const b64 = str.replace(/-/g, "+").replace(/_/g, "/");
      const pad = b64 + "===".slice((b64.length + 3) % 4);
      const bin = atob(pad);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      return JSON.parse(new TextDecoder().decode(bytes));
    } catch {
      return null;
    }
  }

  function generateCodeVerifier(len = 64) {
    const chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~";
    const rand = new Uint8Array(len);
    crypto.getRandomValues(rand);
    let out = "";
    for (let i = 0; i < len; i++) out += chars[rand[i] % chars.length];
    return out;
  }

  async function pkceChallengeFromVerifier(verifier) {
    const data = new TextEncoder().encode(verifier);
    const digest = await crypto.subtle.digest("SHA-256", data);
    return base64UrlEncodeBytes(new Uint8Array(digest));
  }

  async function startSpotifyLogin() {
    const cid = dom.inputSpotifyClientId.value.trim();
    if (!cid) {
      setSpotifyModalStatus("Spotify Client ID를 입력해 주세요.", true);
      return;
    }
    state.settings.spotifyClientId = cid;
    saveSettings();

    const verifier = generateCodeVerifier(64);
    const challenge = await pkceChallengeFromVerifier(verifier);
    const statePayload = encodeStateObj({
      v: verifier,
      cid,
      sa: isStandaloneApp() ? 1 : 0,
    });

    saveJson(STORAGE_KEYS.pkce, { verifier, cid, ts: Date.now() });

    const params = new URLSearchParams({
      client_id: cid,
      response_type: "code",
      redirect_uri: getRedirectUri(),
      code_challenge_method: "S256",
      code_challenge: challenge,
      scope: SPOTIFY_SCOPES,
      state: statePayload,
    });

    window.location.assign(`${SPOTIFY_AUTH_URL}?${params.toString()}`);
  }

  async function handleOAuthCallbackIfPresent() {
    const url = new URL(window.location.href);

    // Pre-populate Client ID if embedded in .mobileconfig URL (?cid=...)
    const urlCid = url.searchParams.get("cid");
    if (urlCid && !state.settings.spotifyClientId) {
      state.settings.spotifyClientId = urlCid.trim();
      saveSettings();
    }

    const error = url.searchParams.get("error");
    const code = url.searchParams.get("code");
    const rawState = url.searchParams.get("state");

    if (error) {
      showToast(`Spotify 인증 취소/오류: ${error}`);
      window.history.replaceState({}, document.title, "/");
      return;
    }

    if (!code) {
      if (urlCid) {
        url.searchParams.delete("cid");
        window.history.replaceState({}, document.title, url.pathname + url.search);
      }
      return;
    }

    const decodedState = rawState ? decodeStateObj(rawState) : null;
    const savedPkce = loadJson(STORAGE_KEYS.pkce, null);
    const verifier = decodedState?.v || savedPkce?.verifier;
    const cid = decodedState?.cid || savedPkce?.cid || state.settings.spotifyClientId;

    window.history.replaceState({}, document.title, "/");

    if (!verifier || !cid) {
      showToast("로그인 검증 정보가 만료되었습니다. 다시 시도해 주세요.");
      return;
    }

    try {
      const body = new URLSearchParams({
        client_id: cid,
        grant_type: "authorization_code",
        code,
        redirect_uri: getRedirectUri(),
        code_verifier: verifier,
      });

      const resp = await fetch(SPOTIFY_TOKEN_URL, {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body,
      });
      const data = await resp.json();
      if (!resp.ok || !data.access_token) {
        throw new Error(data.error_description || data.error || "토큰 발급 실패");
      }

      state.settings.spotifyClientId = cid;
      saveSettings();

      state.tokens = {
        accessToken: data.access_token,
        refreshToken: data.refresh_token || "",
        expiresAt: Date.now() + (Number(data.expires_in) || 3600) * 1000,
        clientId: cid,
      };
      saveJson(STORAGE_KEYS.tokens, state.tokens);
      updateConnectionPill(true, "Spotify 연결됨");
      showToast("Spotify 계정이 연결되었습니다!");
      pollSpotifyNow();

      // If login started in Standalone Home Screen app and iPadOS opened Safari separately, offer 1-tap handoff code
      if (decodedState?.sa === 1 && !isStandaloneApp()) {
        openModal("modalHandoff");
      }
    } catch (err) {
      showToast(`Spotify 로그인 오류: ${err.message}`);
    }
  }

  async function ensureValidSpotifyToken() {
    if (!state.tokens || !state.tokens.accessToken) return null;
    if (Date.now() < (state.tokens.expiresAt || 0) - 60_000) {
      return state.tokens.accessToken;
    }
    if (!state.tokens.refreshToken) {
      return null;
    }
    const cid = state.tokens.clientId || state.settings.spotifyClientId;
    if (!cid) return null;

    try {
      const body = new URLSearchParams({
        grant_type: "refresh_token",
        refresh_token: state.tokens.refreshToken,
        client_id: cid,
      });
      const resp = await fetch(SPOTIFY_TOKEN_URL, {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body,
      });
      if (!resp.ok) {
        if (resp.status === 400 || resp.status === 401) {
          state.tokens = null;
          saveJson(STORAGE_KEYS.tokens, null);
          updateConnectionPill(false, "Spotify 재로그인 필요");
        }
        return null;
      }
      const data = await resp.json();
      state.tokens = {
        accessToken: data.access_token,
        refreshToken: data.refresh_token || state.tokens.refreshToken,
        expiresAt: Date.now() + (Number(data.expires_in) || 3600) * 1000,
        clientId: cid,
      };
      saveJson(STORAGE_KEYS.tokens, state.tokens);
      return state.tokens.accessToken;
    } catch {
      return null;
    }
  }

  function buildHandoffCode() {
    if (!state.tokens) return "";
    return encodeStateObj({
      cid: state.tokens.clientId || state.settings.spotifyClientId,
      at: state.tokens.accessToken,
      rt: state.tokens.refreshToken,
      exp: state.tokens.expiresAt,
    });
  }

  function applyHandoffCode(raw) {
    const obj = decodeStateObj((raw || "").trim());
    if (!obj || !obj.at || !obj.cid) {
      setSpotifyModalStatus("유효하지 않은 연결 코드입니다.", true);
      return;
    }
    state.settings.spotifyClientId = obj.cid;
    saveSettings();
    state.tokens = {
      accessToken: obj.at,
      refreshToken: obj.rt || "",
      expiresAt: obj.exp || Date.now() + 3500_000,
      clientId: obj.cid,
    };
    saveJson(STORAGE_KEYS.tokens, state.tokens);
    dom.inputSpotifyClientId.value = obj.cid;
    dom.inputTokenPaste.value = "";
    updateConnectionPill(true, "Spotify 연결됨");
    closeModal("modalSpotify");
    showToast("홈 화면 앱에 Spotify 연결이 적용되었습니다!");
    pollSpotifyNow();
  }

  // ==================== SPOTIFY POLLING & TRANSPORT CONTROLS ====================
  let pollTimeoutId = null;
  let backoffUntil = 0;

  function scheduleNextPoll(delayMs) {
    clearTimeout(pollTimeoutId);
    pollTimeoutId = setTimeout(pollSpotifyNow, delayMs);
  }

  async function pollSpotifyNow() {
    clearTimeout(pollTimeoutId);

    if (!state.tokens) {
      updateConnectionPill(false, "Spotify 연결 필요");
      return;
    }

    // Pause network polling if tab hidden AND PiP is not active
    if (document.hidden && !state.pipActive) {
      scheduleNextPoll(4000);
      return;
    }

    if (Date.now() < backoffUntil) {
      scheduleNextPoll(backoffUntil - Date.now());
      return;
    }

    const token = await ensureValidSpotifyToken();
    if (!token) {
      scheduleNextPoll(5000);
      return;
    }

    try {
      const resp = await fetch(`${SPOTIFY_API_BASE}/me/player/currently-playing`, {
        headers: { Authorization: `Bearer ${token}` },
      });

      if (resp.status === 429) {
        const retrySec = Number(resp.headers.get("Retry-After") || 5);
        backoffUntil = Date.now() + retrySec * 1000;
        scheduleNextPoll(retrySec * 1000);
        return;
      }

      if (resp.status === 204) {
        updateConnectionPill(true, "Spotify 재생 대기 중");
        if (!state.manualTimerMode) {
          state.isPlaying = false;
          updatePlayPauseIcon();
        }
        scheduleNextPoll(3800);
        return;
      }

      if (!resp.ok) {
        scheduleNextPoll(4500);
        return;
      }

      const data = await resp.json();
      const item = data?.item;
      if (!item) {
        updateConnectionPill(true, "Spotify 재생 대기 중");
        scheduleNextPoll(3800);
        return;
      }

      state.manualTimerMode = false;
      updateConnectionPill(true, "Spotify 연결됨");

      const title = (item.name || "").trim();
      const artists = (item.artists || []).map((a) => a.name).filter(Boolean).join(", ");
      const album = (item.album?.name || "").trim();
      const images = item.album?.images || [];
      const coverUrl = images[0]?.url || "";
      const durSec = (Number(item.duration_ms) || 0) / 1000;
      const posSec = (Number(data.progress_ms) || 0) / 1000;
      const playing = Boolean(data.is_playing);
      const trackKey = makeTrackKey(artists, title);

      state.isPlaying = playing;
      state.durationSec = durSec;
      state.positionSec = posSec;
      state.lastAnchorPos = posSec;
      state.lastAnchorMono = performance.now();

      updatePlayPauseIcon();
      updateTimelineUI();

      if (!state.track || state.track.trackKey !== trackKey) {
        onTrackChanged({
          id: item.id || trackKey,
          title,
          artist: artists,
          album,
          duration: durSec,
          coverUrl,
          trackKey,
        });
      } else if (coverUrl && state.track.coverUrl !== coverUrl) {
        state.track.coverUrl = coverUrl;
        updateCoverArt(coverUrl);
      }

      syncActiveLine(false);
      scheduleNextPoll(playing ? 2400 : 4000);
    } catch {
      scheduleNextPoll(4500);
    }
  }

  async function spotifyCommand(method, endpoint) {
    const token = await ensureValidSpotifyToken();
    if (!token) {
      // Fallback to local manual timer if lyrics are loaded without Spotify connection
      if (state.lyrics && endpoint.includes("play_toggle")) {
        state.manualTimerMode = true;
        state.isPlaying = !state.isPlaying;
        state.lastAnchorPos = state.positionSec;
        state.lastAnchorMono = performance.now();
        updatePlayPauseIcon();
        showToast(state.isPlaying ? "로컬 타이머 재생 시작" : "로컬 타이머 일시정지");
        return;
      }
      openModal("modalSpotify");
      return;
    }

    try {
      const resp = await fetch(`${SPOTIFY_API_BASE}${endpoint}`, {
        method,
        headers: { Authorization: `Bearer ${token}` },
      });
      if (resp.status === 403) {
        showToast("재생 제어/구간 이동은 Spotify Premium 계정에서 지원됩니다.");
        return;
      }
      setTimeout(pollSpotifyNow, 280);
    } catch {
      showToast("Spotify 제어 요청에 실패했습니다.");
    }
  }

  async function togglePlayPause() {
    if (!state.tokens && state.lyrics) {
      state.manualTimerMode = true;
      state.isPlaying = !state.isPlaying;
      state.lastAnchorPos = state.positionSec;
      state.lastAnchorMono = performance.now();
      updatePlayPauseIcon();
      return;
    }
    const endpoint = state.isPlaying ? "/me/player/pause" : "/me/player/play";
    state.isPlaying = !state.isPlaying;
    state.lastAnchorPos = state.positionSec;
    state.lastAnchorMono = performance.now();
    updatePlayPauseIcon();
    await spotifyCommand("PUT", endpoint);
  }

  async function seekToSeconds(targetSec) {
    const clamped = Math.max(0, Math.min(state.durationSec || 9999, targetSec));
    state.positionSec = clamped;
    state.lastAnchorPos = clamped;
    state.lastAnchorMono = performance.now();
    updateTimelineUI();
    syncActiveLine(true);

    if (!state.tokens || state.manualTimerMode) {
      return;
    }
    const ms = Math.round(clamped * 1000);
    await spotifyCommand("PUT", `/me/player/seek?position_ms=${ms}`);
  }

  // ==================== TRACK CHANGE & LYRICS FETCHING ====================
  function updateConnectionPill(connected, text) {
    dom.statusText.textContent = text;
    dom.btnSpotifySetup.classList.toggle("idle", !connected);
  }

  function updateCoverArt(url) {
    if (url) {
      dom.coverImg.src = url;
      dom.coverImg.classList.remove("hidden");
      dom.coverPlaceholder.classList.add("hidden");
      dom.ambientBg.style.backgroundImage = `url("${url}")`;
      dom.ambientBg.classList.add("active");
    } else {
      dom.coverImg.classList.add("hidden");
      dom.coverPlaceholder.classList.remove("hidden");
      dom.ambientBg.classList.remove("active");
    }
  }

  function setSourceBadge(source) {
    if (source) {
      dom.sourceBadge.textContent = source;
      dom.sourceBadge.classList.remove("hidden");
    } else {
      dom.sourceBadge.classList.add("hidden");
    }
  }

  function setTransBadge(text) {
    if (text) {
      dom.transBadge.textContent = text;
      dom.transBadge.classList.remove("hidden");
    } else {
      dom.transBadge.classList.add("hidden");
    }
  }

  function onTrackChanged(track) {
    state.track = track;
    state.lyrics = null;
    state.activeLineIdx = -1;
    state.translateReqId++;

    dom.trackTitle.textContent = track.title || "알 수 없는 곡";
    dom.trackArtist.textContent = track.artist || "알 수 없는 아티스트";
    updateCoverArt(track.coverUrl);
    updateOffsetDisplay();
    setSourceBadge("");
    setTransBadge("");

    fetchLyricsForCurrentTrack(false);
  }

  async function fetchLyricsForCurrentTrack(bypassCache = false) {
    if (!state.track) return;
    const reqId = ++state.fetchReqId;
    const track = state.track;

    if (!bypassCache) {
      const localCached = loadCachedLyricsLocal(track.trackKey);
      if (localCached && localCached.has_lyrics) {
        applyLyricsResult(track, localCached, true);
        return;
      }
    }

    showLyricsLoading();

    try {
      const resp = await fetch("/api/lyrics/fetch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: track.title,
          artist: track.artist,
          album: track.album || "",
          duration: track.duration || 0,
          bypass_cache: bypassCache,
          gemini_api_key: state.settings.geminiApiKey || "",
          gemini_model: state.settings.geminiModel || "",
        }),
      });

      if (reqId !== state.fetchReqId) return;
      const data = await resp.json();

      if (resp.ok && data.found && data.lyrics) {
        saveCachedLyricsLocal(track.trackKey, data.lyrics);
        applyLyricsResult(track, data.lyrics, false);
      } else {
        showNoLyricsState(track);
      }
    } catch {
      if (reqId !== state.fetchReqId) return;
      showNoLyricsState(track);
    }
  }

  function showLyricsLoading() {
    dom.emptyState.classList.add("hidden");
    dom.lyricsContainer.classList.add("hidden");
    dom.loadingState.classList.remove("hidden");
    drawPipFrame();
  }

  function showNoLyricsState(track) {
    state.lyrics = null;
    dom.loadingState.classList.add("hidden");
    dom.lyricsContainer.classList.add("hidden");
    dom.emptyTitle.textContent = "자동 일치하는 가사를 찾지 못했습니다";
    dom.emptyDesc.innerHTML = `<strong>${escapeHtml(track.artist)} — ${escapeHtml(
      track.title
    )}</strong> 곡을 표기 차이로 찾지 못했을 수 있습니다.<br/>상단 <strong>🔍 가사 검색</strong>으로 직접 선택하거나 LRC를 붙여넣어 저장할 수 있습니다.`;
    dom.emptyState.classList.remove("hidden");
    drawPipFrame();
  }

  function applyLyricsResult(track, lyrics, fromLocalCache) {
    state.lyrics = {
      ...lyrics,
      synced_lines: (lyrics.synced_lines || []).map((ln) => ({
        time: Number(ln.time) || 0,
        text: ln.text || "",
        translation: ln.translation || "",
      })),
      plain_translations: lyrics.plain_translations || {},
    };

    if ((!state.durationSec || state.durationSec <= 0) && state.lyrics.duration > 0) {
      state.durationSec = state.lyrics.duration;
      updateTimelineUI();
    }

    let srcLabel = state.lyrics.source || "가사";
    if (fromLocalCache && !srcLabel.includes("(캐시)")) {
      srcLabel += " (캐시)";
    }
    setSourceBadge(srcLabel);

    renderLyricsDOM();
    syncActiveLine(true);

    if (state.settings.autoTranslate) {
      maybeTranslateCurrentLyrics(false);
    }
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderLyricsDOM() {
    const lyrics = state.lyrics;
    if (!lyrics) return;

    dom.emptyState.classList.add("hidden");
    dom.loadingState.classList.add("hidden");
    dom.lyricsContainer.innerHTML = "";
    dom.lyricsContainer.classList.remove("hidden");

    if (lyrics.instrumental && (!lyrics.synced_lines || !lyrics.synced_lines.length)) {
      const row = document.createElement("div");
      row.className = "lyric-row active plain-mode";
      row.innerHTML = `<div class="lyric-orig">♪ 연주곡 (Instrumental)</div>`;
      dom.lyricsContainer.appendChild(row);
      drawPipFrame();
      return;
    }

    const showTrans = state.settings.autoTranslate;

    if (lyrics.synced_lines && lyrics.synced_lines.length > 0) {
      lyrics.synced_lines.forEach((ln, idx) => {
        const row = document.createElement("div");
        row.className = "lyric-row upcoming";
        row.dataset.index = String(idx);

        const origText = ln.text && ln.text.trim() ? ln.text : "♪";
        let html = `<div class="lyric-orig">${escapeHtml(origText)}</div>`;
        if (showTrans && ln.translation) {
          html += `<div class="lyric-trans">(${escapeHtml(ln.translation)})</div>`;
        }
        row.innerHTML = html;
        row.addEventListener("click", () => seekToSeconds(ln.time));
        dom.lyricsContainer.appendChild(row);
      });
    } else if (lyrics.plain_lyrics) {
      const plainMap = lyrics.plain_translations || {};
      for (const rawLine of lyrics.plain_lyrics.split(/\r?\n/)) {
        const trimmed = rawLine.trim();
        const row = document.createElement("div");
        row.className = "lyric-row plain-mode";
        if (!trimmed) {
          row.style.height = "12px";
        } else {
          let html = `<div class="lyric-orig">${escapeHtml(trimmed)}</div>`;
          const tr = plainMap[trimmed];
          if (showTrans && tr) {
            html += `<div class="lyric-trans">(${escapeHtml(tr)})</div>`;
          }
          row.innerHTML = html;
        }
        dom.lyricsContainer.appendChild(row);
      }
    }

    state.activeLineIdx = -1;
    drawPipFrame();
  }

  // ==================== SMOOTH TIMELINE & ACTIVE LINE SYNC ====================
  function findActiveLineIndex(lines, t) {
    if (!lines || !lines.length) return -1;
    let lo = 0;
    let hi = lines.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (lines[mid].time <= t) lo = mid + 1;
      else hi = mid;
    }
    return lo - 1;
  }

  function syncActiveLine(force = false) {
    const lines = state.lyrics?.synced_lines;
    if (!lines || !lines.length) {
      drawPipFrame();
      return;
    }

    const effectiveTime = state.positionSec + getCurrentOffset();
    const idx = findActiveLineIndex(lines, effectiveTime);
    if (idx === state.activeLineIdx && !force) return;

    state.activeLineIdx = idx;
    const rows = dom.lyricsContainer.children;
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      row.classList.remove("past", "active", "upcoming");
      if (i < idx) row.classList.add("past");
      else if (i === idx) row.classList.add("active");
      else row.classList.add("upcoming");
    }

    if (idx >= 0 && idx < rows.length && performance.now() > state.userScrollUntil) {
      const activeEl = rows[idx];
      const container = dom.lyricsScroll;
      const targetTop =
        activeEl.offsetTop - container.clientHeight * 0.36 + activeEl.clientHeight * 0.5;
      container.scrollTo({
        top: Math.max(0, targetTop),
        behavior: force ? "auto" : "smooth",
      });
    }

    drawPipFrame();
  }

  function updatePlayPauseIcon() {
    dom.iconPlay.classList.toggle("hidden", state.isPlaying);
    dom.iconPause.classList.toggle("hidden", !state.isPlaying);
  }

  function updateTimelineUI() {
    const dur = state.durationSec || 0;
    const pos = Math.min(dur > 0 ? dur : state.positionSec, state.positionSec);
    dom.timeCurrent.textContent = formatTime(pos);
    dom.timeTotal.textContent = formatTime(dur);

    if (!state.isScrubbing) {
      if (dur > 0) {
        dom.seekSlider.value = String(Math.round((pos / dur) * 1000));
      } else {
        dom.seekSlider.value = "0";
      }
    }
  }

  // High-precision 80ms interpolation loop (keeps lyric transitions crisp between Spotify polls)
  setInterval(() => {
    if (state.isPlaying) {
      const elapsed = (performance.now() - state.lastAnchorMono) / 1000;
      const nextPos = state.lastAnchorPos + Math.max(0, elapsed);
      state.positionSec =
        state.durationSec > 0 ? Math.min(state.durationSec, nextPos) : nextPos;
      updateTimelineUI();
      syncActiveLine(false);
    }
    if (state.pipActive) {
      drawPipFrame();
    }
  }, 80);

  // ==================== GEMINI FOREIGN LYRICS TRANSLATION ====================
  const HANGUL_RE = /[가-힣]/g;
  const FOREIGN_RE = /[A-Za-zÀ-ÖØ-öø-ÿぁ-んァ-ヶ一-龥А-Яа-яЁё]/g;
  const SECTION_RE = /^\[[^\]]{1,40}\]$/;
  const SYMBOLS_RE = /^[\s♪♫•·.,!?\-~()"']+$/;

  function isLineTranslatable(line) {
    const text = (line || "").trim();
    if (!text || SYMBOLS_RE.test(text) || SECTION_RE.test(text)) return false;
    const hangulCount = (text.match(HANGUL_RE) || []).length;
    const foreignCount = (text.match(FOREIGN_RE) || []).length;
    if (foreignCount < 2) return false;
    if (hangulCount > 0 && hangulCount >= foreignCount * 0.6) return false;
    return true;
  }

  function needsKoreanTranslation(lyrics) {
    if (!lyrics || lyrics.instrumental) return false;
    const lines =
      lyrics.synced_lines && lyrics.synced_lines.length
        ? lyrics.synced_lines.map((l) => l.text.trim()).filter(Boolean)
        : (lyrics.plain_lyrics || "")
            .split(/\r?\n/)
            .map((l) => l.trim())
            .filter(Boolean);

    if (!lines.length) return false;
    const joined = lines.join("\n");
    const hangulCount = (joined.match(HANGUL_RE) || []).length;
    const foreignCount = (joined.match(FOREIGN_RE) || []).length;
    const total = hangulCount + foreignCount;
    if (foreignCount < 12 || total === 0) return false;

    if (hangulCount / total < 0.35) return true;
    const translatable = lines.filter(isLineTranslatable).length;
    return translatable >= 4 && translatable / lines.length >= 0.35;
  }

  function simpleHash(str) {
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return (h >>> 0).toString(16);
  }

  async function listAvailableGeminiModels(apiKey) {
    const key = (apiKey || "").trim();
    if (!key) throw new Error("API 키를 먼저 입력해 주세요.");

    const resp = await fetch(`${GEMINI_API_BASE}?key=${encodeURIComponent(key)}&pageSize=100`);
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data?.error?.message || `모델 조회 실패 (${resp.status})`);
    }

    const models = [];
    const seen = new Set();
    for (const item of data.models || []) {
      const methods = item.supportedGenerationMethods || [];
      if (!methods.includes("generateContent")) continue;
      let modelId = String(item.name || "").replace(/^models\//, "");
      const low = modelId.toLowerCase();
      if (!low.includes("gemini")) continue;
      if (EXCLUDED_GEMINI_TOKENS.some((tok) => low.includes(tok))) continue;
      if (seen.has(modelId)) continue;
      seen.add(modelId);
      models.push({
        id: modelId,
        displayName: item.displayName || modelId,
      });
    }

    models.sort((a, b) => {
      const na = (a.id.match(/\d+/g) || [0]).slice(0, 2).map(Number);
      const nb = (b.id.match(/\d+/g) || [0]).slice(0, 2).map(Number);
      if ((nb[0] || 0) !== (na[0] || 0)) return (nb[0] || 0) - (na[0] || 0);
      if ((nb[1] || 0) !== (na[1] || 0)) return (nb[1] || 0) - (na[1] || 0);
      const pa = /exp|preview/.test(a.id) ? 1 : 0;
      const pb = /exp|preview/.test(b.id) ? 1 : 0;
      return pa - pb;
    });

    return models;
  }

  function extractJsonDict(rawText) {
    let raw = String(rawText || "").trim();
    if (raw.startsWith("```")) {
      raw = raw.replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/, "");
    }
    try {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
    } catch {}
    const s = raw.indexOf("{");
    const e = raw.lastIndexOf("}");
    if (s !== -1 && e > s) {
      try {
        return JSON.parse(raw.slice(s, e + 1));
      } catch {}
    }
    return {};
  }

  async function maybeTranslateCurrentLyrics(bypassCache = false) {
    const lyrics = state.lyrics;
    if (!lyrics || !state.settings.autoTranslate) {
      setTransBadge("");
      return;
    }
    if (!needsKoreanTranslation(lyrics)) {
      setTransBadge("");
      return;
    }

    const apiKey = (state.settings.geminiApiKey || "").trim();
    const model = (state.settings.geminiModel || "").trim();
    if (!apiKey) {
      setTransBadge("번역: API 키 필요");
      return;
    }
    if (!model) {
      setTransBadge("번역: 모델 선택 필요");
      return;
    }

    const allLines =
      lyrics.synced_lines && lyrics.synced_lines.length
        ? lyrics.synced_lines.map((l) => l.text.trim()).filter(Boolean)
        : (lyrics.plain_lyrics || "")
            .split(/\r?\n/)
            .map((l) => l.trim())
            .filter(Boolean);

    const trackKey =
      state.track?.trackKey || makeTrackKey(lyrics.artist_name, lyrics.track_name);
    const cacheKey = `${STORAGE_KEYS.transPrefix}${trackKey}::${simpleHash(allLines.join("\n"))}`;

    if (!bypassCache) {
      const cachedMap = loadJson(cacheKey, null);
      if (cachedMap && typeof cachedMap === "object") {
        applyTranslationMapping(cachedMap);
        return;
      }
    }

    const reqId = ++state.translateReqId;
    setTransBadge("Gemini 번역 중...");

    const uniqueLines = [];
    const seen = new Set();
    for (const ln of allLines) {
      if (!seen.has(ln) && isLineTranslatable(ln)) {
        seen.add(ln);
        uniqueLines.push(ln);
      }
    }

    if (!uniqueLines.length) {
      setTransBadge("");
      return;
    }

    const systemInstruction =
      "You are an expert song lyrics translator who translates English, Japanese, and other " +
      "foreign song lyrics (including Western hip-hop slang, pop idioms, and J-Pop nuance) " +
      "into natural, expressive Korean.\n" +
      "Rules:\n" +
      "1. Input is a JSON object mapping string line IDs to original lyric lines.\n" +
      "2. Return ONLY a JSON object with the exact same string IDs mapped to Korean translations.\n" +
      "3. Keep each translation concise (one line) and natural for reading under the original lyric.\n" +
      "4. Do NOT wrap translations in parentheses.\n" +
      '5. If a line is already Korean or meaningless vocal ad-libs ("Yeah", "Ooh", "La la"), return "".';

    const mapping = {};
    const chunkSize = 80;

    try {
      for (let start = 0; start < uniqueLines.length; start += chunkSize) {
        const chunk = uniqueLines.slice(start, start + chunkSize);
        const indexed = {};
        chunk.forEach((line, i) => {
          indexed[String(i)] = line;
        });

        const userPrompt =
          `Song: ${lyrics.track_name || state.track?.title || ""} — ${
            lyrics.artist_name || state.track?.artist || ""
          }\n` +
          `Translate the following lyric lines to natural Korean JSON:\n` +
          JSON.stringify(indexed);

        const resp = await fetch(
          `${GEMINI_API_BASE}/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(
            apiKey
          )}`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              systemInstruction: { parts: [{ text: systemInstruction }] },
              contents: [{ parts: [{ text: userPrompt }] }],
              generationConfig: {
                responseMimeType: "application/json",
                temperature: 0.25,
              },
            }),
          }
        );

        if (reqId !== state.translateReqId) return;
        const data = await resp.json();
        if (!resp.ok) {
          throw new Error(data?.error?.message || `HTTP ${resp.status}`);
        }

        const textOut = (data?.candidates?.[0]?.content?.parts || [])
          .map((p) => p.text || "")
          .join("");
        const parsed = extractJsonDict(textOut);

        Object.entries(indexed).forEach(([idxStr, orig]) => {
          let tr = String(parsed[idxStr] || "").trim();
          if (tr.startsWith("(") && tr.endsWith(")") && tr.length > 2) {
            tr = tr.slice(1, -1).trim();
          }
          if (tr && tr.toLowerCase() !== orig.toLowerCase()) {
            mapping[orig] = tr;
          }
        });
      }

      if (reqId !== state.translateReqId) return;
      if (Object.keys(mapping).length > 0) {
        saveJson(cacheKey, mapping);
        applyTranslationMapping(mapping);
      } else {
        setTransBadge("");
      }
    } catch (err) {
      if (reqId !== state.translateReqId) return;
      setTransBadge("번역 오류");
      showToast(`Gemini 번역 오류: ${err.message}`);
    }
  }

  function applyTranslationMapping(mapping) {
    if (!state.lyrics) return;
    let applied = false;
    if (state.lyrics.synced_lines && state.lyrics.synced_lines.length) {
      for (const ln of state.lyrics.synced_lines) {
        const tr = (mapping[ln.text.trim()] || "").trim();
        if (tr) {
          ln.translation = tr;
          applied = true;
        }
      }
    } else if (state.lyrics.plain_lyrics) {
      state.lyrics.plain_translations = mapping;
      applied = Object.keys(mapping).length > 0;
    }
    setTransBadge(applied ? "Gemini 번역됨" : "");
    renderLyricsDOM();
    syncActiveLine(true);
  }

  // ==================== iPadOS PiP (PICTURE-IN-PICTURE) SUBTITLE OVERLAY ====================
  function drawOutlinedText(ctx, text, x, y, maxWidth, font, fillStyle, strokeWidth = 5) {
    ctx.font = font;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    ctx.miterLimit = 2;
    ctx.lineWidth = strokeWidth;
    ctx.strokeStyle = "rgba(0, 0, 0, 0.92)";
    ctx.strokeText(text, x, y, maxWidth);
    ctx.fillStyle = fillStyle;
    ctx.fillText(text, x, y, maxWidth);
  }

  function drawPipFrame() {
    const canvas = dom.pipCanvas;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;

    // Rich dark subtitle stage
    const grad = ctx.createLinearGradient(0, 0, W, H);
    grad.addColorStop(0, "#111614");
    grad.addColorStop(0.5, "#121212");
    grad.addColorStop(1, "#161920");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);

    // Top track header bar
    const titleStr = state.track
      ? `${state.track.artist ? state.track.artist + " — " : ""}${state.track.title}`
      : "Spotify 자동 가사 뷰어 (iPadOS)";

    ctx.fillStyle = state.isPlaying ? "#1ED760" : "#777777";
    ctx.beginPath();
    ctx.arc(34, 30, 6, 0, Math.PI * 2);
    ctx.fill();

    ctx.font = '600 20px "Pretendard", -apple-system, sans-serif';
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "rgba(255, 255, 255, 0.72)";
    ctx.fillText(titleStr.slice(0, 56), 50, 30, W - 90);

    const lines = state.lyrics?.synced_lines || [];
    const showTrans = state.settings.autoTranslate;
    const maxW = W - 72;

    if (lines.length > 0) {
      const idx = state.activeLineIdx;
      const activeLine = idx >= 0 ? lines[idx] : null;
      const nextLine1 = idx + 1 < lines.length ? lines[idx + 1] : null;
      const nextLine2 = idx + 2 < lines.length ? lines[idx + 2] : null;

      const curText = activeLine ? activeLine.text || "♪" : "♪ 간주 중...";
      const curTrans =
        showTrans && activeLine && activeLine.translation ? `(${activeLine.translation})` : "";

      if (state.settings.pipLines === 3) {
        drawOutlinedText(
          ctx,
          curText,
          W / 2,
          curTrans ? 105 : 118,
          maxW,
          '800 36px "Pretendard", -apple-system, sans-serif',
          "#FFFFFF",
          6
        );
        if (curTrans) {
          drawOutlinedText(
            ctx,
            curTrans,
            W / 2,
            148,
            maxW,
            '600 25px "Pretendard", -apple-system, sans-serif',
            "#9EF5BE",
            5
          );
        }
        if (nextLine1) {
          drawOutlinedText(
            ctx,
            nextLine1.text || "♪",
            W / 2,
            202,
            maxW,
            '600 26px "Pretendard", -apple-system, sans-serif',
            "rgba(215, 215, 215, 0.68)",
            4
          );
        }
        if (nextLine2) {
          drawOutlinedText(
            ctx,
            nextLine2.text || "♪",
            W / 2,
            246,
            maxW,
            '500 23px "Pretendard", -apple-system, sans-serif',
            "rgba(180, 180, 180, 0.45)",
            4
          );
        }
      } else {
        // 2-line clean cinema subtitle layout
        drawOutlinedText(
          ctx,
          curText,
          W / 2,
          curTrans ? 118 : 138,
          maxW,
          '800 40px "Pretendard", -apple-system, sans-serif',
          "#FFFFFF",
          7
        );
        if (curTrans) {
          drawOutlinedText(
            ctx,
            curTrans,
            W / 2,
            168,
            maxW,
            '600 28px "Pretendard", -apple-system, sans-serif',
            "#9EF5BE",
            5
          );
        }
        if (nextLine1) {
          drawOutlinedText(
            ctx,
            nextLine1.text || "♪",
            W / 2,
            234,
            maxW,
            '600 27px "Pretendard", -apple-system, sans-serif',
            "rgba(210, 210, 210, 0.62)",
            4
          );
        }
      }
    } else if (state.lyrics?.plain_lyrics) {
      drawOutlinedText(
        ctx,
        "싱크 타임스탬프가 없는 일반 가사입니다",
        W / 2,
        165,
        maxW,
        '700 30px "Pretendard", -apple-system, sans-serif',
        "#CCCCCC",
        5
      );
    } else {
      drawOutlinedText(
        ctx,
        state.track ? "가사를 검색하고 있습니다..." : "노래를 재생하면 실시간 자막이 표시됩니다",
        W / 2,
        165,
        maxW,
        '700 30px "Pretendard", -apple-system, sans-serif',
        "#BDBDBD",
        5
      );
    }

    // Subtle bottom progress bar
    ctx.fillStyle = "rgba(255, 255, 255, 0.12)";
    ctx.fillRect(0, H - 7, W, 7);
    if (state.durationSec > 0) {
      const ratio = Math.max(0, Math.min(1, state.positionSec / state.durationSec));
      ctx.fillStyle = "#1DB954";
      ctx.fillRect(0, H - 7, W * ratio, 7);
    }
  }

  function startSilentKeepAlive() {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      if (!state.audioKeepAliveCtx) {
        const ctx = new AudioCtx();
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        gain.gain.value = 0.00001; // Inaudible keep-alive for iPadOS background timer continuity
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start();
        state.audioKeepAliveCtx = ctx;
      } else if (state.audioKeepAliveCtx.state === "suspended") {
        state.audioKeepAliveCtx.resume();
      }
    } catch {}
  }

  function stopSilentKeepAlive() {
    try {
      if (state.audioKeepAliveCtx && state.audioKeepAliveCtx.state === "running") {
        state.audioKeepAliveCtx.suspend();
      }
    } catch {}
  }

  async function togglePipSubtitle() {
    const video = dom.pipVideo;
    drawPipFrame();

    try {
      // Exit if already in PiP
      if (document.pictureInPictureElement === video) {
        await document.exitPictureInPicture();
        return;
      }
      if (video.webkitPresentationMode === "picture-in-picture") {
        video.webkitSetPresentationMode("inline");
        return;
      }

      if (!state.pipStreamInitialized) {
        if (typeof dom.pipCanvas.captureStream !== "function") {
          showToast("이 브라우저는 PiP 캔버스 스트림을 지원하지 않습니다. iPad Slide Over를 사용해 보세요.");
          return;
        }
        video.srcObject = dom.pipCanvas.captureStream(15);
        state.pipStreamInitialized = true;
      }

      startSilentKeepAlive();
      await video.play();

      if (typeof video.requestPictureInPicture === "function") {
        await video.requestPictureInPicture();
      } else if (
        typeof video.webkitSupportsPresentationMode === "function" &&
        video.webkitSupportsPresentationMode("picture-in-picture")
      ) {
        video.webkitSetPresentationMode("picture-in-picture");
      } else {
        showToast("PiP 모드를 열 수 없습니다. iPad Slide Over 멀티태스킹을 활용해 보세요.");
      }
    } catch (err) {
      showToast(`PiP 실행 안내: 화면을 한 번 터치한 뒤 다시 눌러주세요 (${err.message})`);
    }
  }

  // ==================== SCREEN WAKE LOCK ====================
  async function toggleWakeLock() {
    if (!("wakeLock" in navigator)) {
      showToast("이 iPadOS 버전에서는 화면 켜짐 유지 API가 지원되지 않습니다.");
      return;
    }
    try {
      if (state.wakeLock) {
        await state.wakeLock.release();
        state.wakeLock = null;
        dom.btnWakeLock.classList.remove("active");
        showToast("화면 켜짐 유지가 해제되었습니다.");
      } else {
        state.wakeLock = await navigator.wakeLock.request("screen");
        dom.btnWakeLock.classList.add("active");
        state.wakeLock.addEventListener("release", () => {
          state.wakeLock = null;
          dom.btnWakeLock.classList.remove("active");
        });
        showToast("가사 감상 중 아이패드 화면이 꺼지지 않도록 유지합니다.");
      }
    } catch {
      showToast("화면 켜짐 유지를 활성화할 수 없습니다.");
    }
  }

  // ==================== MANUAL 5-SOURCE SEARCH DIALOG ====================
  function openManualSearchModal() {
    const defaultQ = state.track
      ? `${state.track.artist} ${state.track.title}`.trim()
      : "";
    if (defaultQ && !dom.inputManualQuery.value) {
      dom.inputManualQuery.value = defaultQ;
    }
    dom.inputCustomTitle.value = state.track?.title || "";
    dom.inputCustomArtist.value = state.track?.artist || "";
    openModal("modalSearch");
    if (defaultQ) {
      runManualSearch();
    }
  }

  async function runManualSearch() {
    const q = dom.inputManualQuery.value.trim();
    if (!q) return;

    const reqId = ++state.searchReqId;
    state.allCandidates = [];
    state.selectedCandIdx = -1;
    state.resolvedMap = {};
    dom.searchResultsList.innerHTML = `<div class="search-placeholder">5개 가사 사이트(VIBE · NetEase · FLO · LRCLIB · Genius) 검색 중...</div>`;
    dom.searchPreviewPane.innerHTML = `<div class="search-placeholder">검색 결과를 기다리는 중...</div>`;

    try {
      const resp = await fetch(`/api/lyrics/search?q=${encodeURIComponent(q)}`);
      if (reqId !== state.searchReqId) return;
      const data = await resp.json();
      state.allCandidates = data.candidates || [];
      renderSearchCandidateList();
    } catch {
      if (reqId !== state.searchReqId) return;
      dom.searchResultsList.innerHTML = `<div class="search-placeholder">검색 요청 중 오류가 발생했습니다.</div>`;
    }
  }

  function renderSearchCandidateList() {
    const filter = state.activeProviderFilter;
    const filtered = state.allCandidates
      .map((c, idx) => ({ c, idx }))
      .filter(({ c }) => filter === "전체" || c.provider === filter);

    if (!filtered.length) {
      dom.searchResultsList.innerHTML = `<div class="search-placeholder">조건에 맞는 가사 후보가 없습니다.</div>`;
      return;
    }

    dom.searchResultsList.innerHTML = "";
    filtered.forEach(({ c, idx }) => {
      const item = document.createElement("div");
      item.className = "cand-item" + (idx === state.selectedCandIdx ? " selected" : "");
      const durText = c.duration > 0 ? ` · ${formatTime(c.duration)}` : "";
      const syncTag = c.has_synced
        ? `<span class="cand-badge sync">싱크</span>`
        : `<span class="cand-badge">일반</span>`;
      item.innerHTML = `
        <div class="cand-top">
          <span class="cand-badge">${escapeHtml(c.provider)}</span>
          ${syncTag}
          <span>${escapeHtml(c.track_name)}</span>
        </div>
        <div class="cand-sub">${escapeHtml(c.artist_name)}${
        c.album_name ? " · " + escapeHtml(c.album_name) : ""
      }${durText}</div>
      `;
      item.addEventListener("click", () => selectSearchCandidate(idx));
      dom.searchResultsList.appendChild(item);
    });
  }

  async function selectSearchCandidate(idx) {
    state.selectedCandIdx = idx;
    renderSearchCandidateList();

    const cand = state.allCandidates[idx];
    if (!cand) return;

    if (cand.preloaded_result) {
      state.resolvedMap[idx] = cand.preloaded_result;
      renderCandidatePreview(cand.preloaded_result);
      return;
    }

    if (state.resolvedMap[idx]) {
      renderCandidatePreview(state.resolvedMap[idx]);
      return;
    }

    const reqId = ++state.previewReqId;
    dom.searchPreviewPane.innerHTML = `<div class="search-placeholder">${escapeHtml(
      cand.provider
    )}에서 가사 전문을 불러오는 중...</div>`;

    try {
      const resp = await fetch("/api/lyrics/resolve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(cand),
      });
      if (reqId !== state.previewReqId) return;
      const data = await resp.json();
      if (resp.ok && data.lyrics) {
        state.resolvedMap[idx] = data.lyrics;
        renderCandidatePreview(data.lyrics);
      } else {
        dom.searchPreviewPane.innerHTML = `<div class="search-placeholder">가사를 불러오지 못했습니다.</div>`;
      }
    } catch {
      if (reqId !== state.previewReqId) return;
      dom.searchPreviewPane.innerHTML = `<div class="search-placeholder">가사 미리보기 실패</div>`;
    }
  }

  function renderCandidatePreview(lyrics) {
    if (!lyrics) return;
    if (lyrics.synced_lines && lyrics.synced_lines.length) {
      const previewText = lyrics.synced_lines
        .map((ln) => `[${formatTime(ln.time)}] ${ln.text}`)
        .join("\n");
      dom.searchPreviewPane.textContent = previewText;
    } else {
      dom.searchPreviewPane.textContent = lyrics.plain_lyrics || "(가사 없음)";
    }
  }

  function applyManualSelection() {
    let chosen = null;

    if (state.activeSearchTab === "tabCustom") {
      const raw = dom.textareaCustomLyrics.value.trim();
      if (!raw) {
        showToast("붙여넣을 가사 내용을 입력해 주세요.");
        return;
      }
      const synced = parseLrcClient(raw);
      const tName = dom.inputCustomTitle.value.trim() || state.track?.title || "직접 입력 곡";
      const aName = dom.inputCustomArtist.value.trim() || state.track?.artist || "";
      chosen = {
        track_name: tName,
        artist_name: aName,
        album_name: state.track?.album || "",
        duration: state.track?.duration || (synced.length ? synced[synced.length - 1].time + 15 : 180),
        synced_lines: synced,
        plain_lyrics: synced.length ? synced.map((l) => l.text).join("\n") : raw,
        instrumental: false,
        source: "직접 입력",
        is_synced: synced.length > 0,
        has_lyrics: true,
      };
    } else {
      if (state.selectedCandIdx < 0) {
        showToast("목록에서 적용할 가사를 먼저 선택해 주세요.");
        return;
      }
      chosen = state.resolvedMap[state.selectedCandIdx];
      if (!chosen) {
        showToast("가사 미리보기 로딩이 끝난 뒤 다시 눌러주세요.");
        return;
      }
    }

    // If no active Spotify track is playing, create a virtual track so user can play immediately with local timer!
    if (!state.track) {
      const dur =
        chosen.duration > 0
          ? chosen.duration
          : chosen.synced_lines?.length
          ? chosen.synced_lines[chosen.synced_lines.length - 1].time + 20
          : 210;
      state.track = {
        id: "manual",
        title: chosen.track_name || "선택한 가사",
        artist: chosen.artist_name || "",
        album: chosen.album_name || "",
        duration: dur,
        coverUrl: "",
        trackKey: makeTrackKey(chosen.artist_name, chosen.track_name),
      };
      dom.trackTitle.textContent = state.track.title;
      dom.trackArtist.textContent = state.track.artist || "수동 타이머 모드 (▶ 버튼으로 싱크 재생)";
      state.durationSec = dur;
      state.positionSec = 0;
      state.lastAnchorPos = 0;
      state.lastAnchorMono = performance.now();
      state.manualTimerMode = true;
      updateTimelineUI();
      updateOffsetDisplay();
    }

    saveCachedLyricsLocal(state.track.trackKey, chosen);
    applyLyricsResult(state.track, chosen, false);
    closeModal("modalSearch");
    showToast("선택한 가사가 적용되었습니다!");
  }

  // ==================== EVENT BINDINGS ====================
  function setSpotifyModalStatus(msg, isError = false) {
    dom.spotifyAuthStatus.textContent = msg;
    dom.spotifyAuthStatus.classList.toggle("error", isError);
  }

  function setGeminiModalStatus(msg, isError = false) {
    dom.geminiStatusMsg.textContent = msg;
    dom.geminiStatusMsg.classList.toggle("error", isError);
  }

  function bindEvents() {
    // Close modals
    document.querySelectorAll("[data-close]").forEach((btn) => {
      btn.addEventListener("click", () => closeModal(btn.dataset.close));
    });
    document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) backdrop.classList.add("hidden");
      });
    });

    // Pause auto-scroll for 3.5s on user touch/wheel
    const pauseAutoScroll = () => {
      state.userScrollUntil = performance.now() + 3500;
    };
    dom.lyricsScroll.addEventListener("touchstart", pauseAutoScroll, { passive: true });
    dom.lyricsScroll.addEventListener("wheel", pauseAutoScroll, { passive: true });

    // Spotify Setup Modal
    const openSpotify = () => {
      dom.inputRedirectUri.value = getRedirectUri();
      dom.inputSpotifyClientId.value = state.settings.spotifyClientId || "";
      const connected = Boolean(state.tokens?.accessToken);
      dom.btnSpotifyLogout.classList.toggle("hidden", !connected);
      setSpotifyModalStatus(
        connected ? "현재 Spotify 계정과 정상 연결되어 있습니다." : "",
        false
      );
      openModal("modalSpotify");
    };
    dom.btnSpotifySetup.addEventListener("click", openSpotify);
    dom.btnEmptySpotify.addEventListener("click", openSpotify);

    dom.btnCopyRedirect.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(getRedirectUri());
        showToast("Redirect URI가 복사되었습니다!");
      } catch {
        dom.inputRedirectUri.select();
        showToast("주소를 길게 눌러 복사해 주세요.");
      }
    });

    dom.btnSpotifyLogin.addEventListener("click", startSpotifyLogin);
    dom.btnSpotifyLogout.addEventListener("click", () => {
      state.tokens = null;
      saveJson(STORAGE_KEYS.tokens, null);
      updateConnectionPill(false, "Spotify 연결 필요");
      closeModal("modalSpotify");
      showToast("Spotify 연결이 해제되었습니다.");
    });

    dom.btnApplyTokenPaste.addEventListener("click", () => {
      applyHandoffCode(dom.inputTokenPaste.value);
    });

    dom.btnCopyHandoffCode.addEventListener("click", async () => {
      const code = buildHandoffCode();
      try {
        await navigator.clipboard.writeText(code);
        showToast("연결 코드가 복사되었습니다! 홈 화면 앱의 Spotify 설정에 붙여넣으세요.");
      } catch {
        showToast("복사에 실패했습니다.");
      }
    });

    // iPad .mobileconfig Profile Modal
    dom.btnProfileModal.addEventListener("click", () => {
      dom.inputProfileLabel.value = state.settings.profileLabel || "Spotify 가사";
      openModal("modalProfile");
    });

    dom.btnDownloadProfile.addEventListener("click", () => {
      const label = dom.inputProfileLabel.value.trim() || "Spotify 가사";
      state.settings.profileLabel = label;
      saveSettings();

      const appUrl = new URL(window.location.origin + "/");
      if (state.settings.spotifyClientId) {
        appUrl.searchParams.set("cid", state.settings.spotifyClientId);
      }
      const dlUrl = `/api/profile.mobileconfig?label=${encodeURIComponent(
        label
      )}&url=${encodeURIComponent(appUrl.toString())}`;
      window.location.assign(dlUrl);
    });

    // Wake Lock & PiP
    dom.btnWakeLock.addEventListener("click", toggleWakeLock);
    dom.btnPipToggle.addEventListener("click", togglePipSubtitle);

    dom.pipVideo.addEventListener("enterpictureinpicture", () => {
      state.pipActive = true;
      dom.btnPipToggle.classList.add("active");
    });
    dom.pipVideo.addEventListener("leavepictureinpicture", () => {
      state.pipActive = false;
      dom.btnPipToggle.classList.remove("active");
      stopSilentKeepAlive();
    });
    dom.pipVideo.addEventListener("webkitpresentationmodechanged", () => {
      const inPip = dom.pipVideo.webkitPresentationMode === "picture-in-picture";
      state.pipActive = inPip;
      dom.btnPipToggle.classList.toggle("active", inPip);
      if (!inPip) stopSilentKeepAlive();
    });

    // Transport & Seek
    dom.btnPlayPause.addEventListener("click", togglePlayPause);
    dom.btnNext.addEventListener("click", () => spotifyCommand("POST", "/me/player/next"));
    dom.btnPrev.addEventListener("click", () => spotifyCommand("POST", "/me/player/previous"));

    dom.seekSlider.addEventListener("input", () => {
      state.isScrubbing = true;
      const ratio = Number(dom.seekSlider.value) / 1000;
      dom.timeCurrent.textContent = formatTime((state.durationSec || 0) * ratio);
    });
    dom.seekSlider.addEventListener("change", () => {
      const ratio = Number(dom.seekSlider.value) / 1000;
      state.isScrubbing = false;
      if (state.durationSec > 0) {
        seekToSeconds(state.durationSec * ratio);
      }
    });

    // Sync Offset, Font Size, PiP Lines
    dom.btnSyncMinus.addEventListener("click", () => setCurrentOffset(getCurrentOffset() - 0.5));
    dom.btnSyncPlus.addEventListener("click", () => setCurrentOffset(getCurrentOffset() + 0.5));
    dom.btnSyncReset.addEventListener("click", () => setCurrentOffset(0.0));

    dom.btnFontMinus.addEventListener("click", () => {
      state.settings.fontSize = Math.max(15, state.settings.fontSize - 2);
      saveSettings();
      applyFontSize();
      syncActiveLine(true);
    });
    dom.btnFontPlus.addEventListener("click", () => {
      state.settings.fontSize = Math.min(38, state.settings.fontSize + 2);
      saveSettings();
      applyFontSize();
      syncActiveLine(true);
    });

    dom.btnPipLines.textContent = `PiP ${state.settings.pipLines}줄`;
    dom.btnPipLines.addEventListener("click", () => {
      state.settings.pipLines = state.settings.pipLines === 2 ? 3 : 2;
      dom.btnPipLines.textContent = `PiP ${state.settings.pipLines}줄`;
      saveSettings();
      drawPipFrame();
    });

    // Refresh Lyrics
    dom.btnRefreshLyrics.addEventListener("click", () => {
      if (!state.track) {
        pollSpotifyNow();
        return;
      }
      deleteCachedLyricsLocal(state.track.trackKey);
      fetchLyricsForCurrentTrack(true);
    });

    // Gemini Translation Toggle & Modal
    const syncTransToggleBtn = () => {
      dom.btnTranslateToggle.classList.toggle("active", Boolean(state.settings.autoTranslate));
    };
    syncTransToggleBtn();

    dom.btnTranslateToggle.addEventListener("click", () => {
      if (!state.settings.autoTranslate && (!state.settings.geminiApiKey || !state.settings.geminiModel)) {
        openGeminiModal();
        return;
      }
      state.settings.autoTranslate = !state.settings.autoTranslate;
      saveSettings();
      syncTransToggleBtn();
      if (state.settings.autoTranslate) {
        renderLyricsDOM();
        maybeTranslateCurrentLyrics(false);
      } else {
        state.translateReqId++;
        setTransBadge("");
        renderLyricsDOM();
        syncActiveLine(true);
      }
    });

    const openGeminiModal = () => {
      dom.inputGeminiKey.value = state.settings.geminiApiKey || "";
      dom.chkAutoTranslate.checked = Boolean(state.settings.autoTranslate);
      setGeminiModalStatus("");
      if (state.settings.geminiModel) {
        dom.selectGeminiModel.innerHTML = `<option value="${escapeHtml(
          state.settings.geminiModel
        )}">${escapeHtml(state.settings.geminiModel)}</option>`;
        dom.selectGeminiModel.disabled = false;
      }
      openModal("modalGemini");
    };
    dom.btnTranslateSettings.addEventListener("click", openGeminiModal);

    dom.btnLoadGeminiModels.addEventListener("click", async () => {
      const key = dom.inputGeminiKey.value.trim();
      setGeminiModalStatus("사용 가능한 Gemini 모델 조회 중...");
      try {
        const models = await listAvailableGeminiModels(key);
        if (!models.length) {
          setGeminiModalStatus("사용 가능한 Gemini 텍스트 모델을 찾지 못했습니다.", true);
          return;
        }
        dom.selectGeminiModel.innerHTML = "";
        models.forEach((m) => {
          const opt = document.createElement("option");
          opt.value = m.id;
          opt.textContent = `${m.displayName} (${m.id})`;
          if (m.id === state.settings.geminiModel) opt.selected = true;
          dom.selectGeminiModel.appendChild(opt);
        });
        dom.selectGeminiModel.disabled = false;
        setGeminiModalStatus(`${models.length}개 모델을 불러왔습니다. 모델을 선택해 주세요.`);
      } catch (err) {
        setGeminiModalStatus(err.message, true);
      }
    });

    dom.btnTestGemini.addEventListener("click", async () => {
      const key = dom.inputGeminiKey.value.trim();
      const model = dom.selectGeminiModel.value;
      if (!key || !model) {
        setGeminiModalStatus("API 키와 모델을 먼저 선택해 주세요.", true);
        return;
      }
      setGeminiModalStatus("Gemini 연결 테스트 중...");
      try {
        const resp = await fetch(
          `${GEMINI_API_BASE}/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(
            key
          )}`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              contents: [{ parts: [{ text: 'Reply with JSON: {"ok":"연결 성공"}' }] }],
              generationConfig: { responseMimeType: "application/json", maxOutputTokens: 32 },
            }),
          }
        );
        if (resp.ok) {
          setGeminiModalStatus(`연결 성공! (${model})`);
        } else {
          const d = await resp.json().catch(() => ({}));
          setGeminiModalStatus(d?.error?.message || `오류 (${resp.status})`, true);
        }
      } catch (err) {
        setGeminiModalStatus(`네트워크 오류: ${err.message}`, true);
      }
    });

    dom.btnClearTransCache.addEventListener("click", () => {
      const toRemove = [];
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k && k.startsWith(STORAGE_KEYS.transPrefix)) toRemove.push(k);
      }
      toRemove.forEach((k) => localStorage.removeItem(k));
      setGeminiModalStatus(`번역 캐시 ${toRemove.length}곡이 초기화되었습니다.`);
    });

    dom.btnSaveGemini.addEventListener("click", () => {
      state.settings.geminiApiKey = dom.inputGeminiKey.value.trim();
      state.settings.geminiModel = dom.selectGeminiModel.value || state.settings.geminiModel;
      state.settings.autoTranslate = dom.chkAutoTranslate.checked;
      saveSettings();
      syncTransToggleBtn();
      closeModal("modalGemini");

      if (state.settings.autoTranslate && state.lyrics) {
        maybeTranslateCurrentLyrics(false);
      } else {
        setTransBadge("");
        renderLyricsDOM();
      }
    });

    // Manual Search Dialog
    dom.btnManualSearch.addEventListener("click", openManualSearchModal);
    dom.btnEmptySearch.addEventListener("click", openManualSearchModal);
    dom.btnRunSearch.addEventListener("click", runManualSearch);
    dom.inputManualQuery.addEventListener("keydown", (e) => {
      if (e.key === "Enter") runManualSearch();
    });

    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const tabId = btn.dataset.tab;
        state.activeSearchTab = tabId;
        $("tabOnline").classList.toggle("hidden", tabId !== "tabOnline");
        $("tabCustom").classList.toggle("hidden", tabId !== "tabCustom");
      });
    });

    dom.providerFilterRow.querySelectorAll(".filter-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        dom.providerFilterRow
          .querySelectorAll(".filter-chip")
          .forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        state.activeProviderFilter = chip.dataset.provider;
        renderSearchCandidateList();
      });
    });

    dom.btnApplySelectedLyrics.addEventListener("click", applyManualSelection);
    dom.btnDeleteSavedLyrics.addEventListener("click", () => {
      if (state.track?.trackKey) {
        deleteCachedLyricsLocal(state.track.trackKey);
        closeModal("modalSearch");
        fetchLyricsForCurrentTrack(true);
        showToast("저장된 가사를 초기화하고 다시 검색합니다.");
      }
    });
  }

  // ==================== BOOTSTRAP ====================
  async function init() {
    applyFontSize();
    updateOffsetDisplay();
    bindEvents();
    drawPipFrame();

    // Hide "프로파일 설치" primary CTA subtly when already running inside installed Home Screen Web Clip
    if (isStandaloneApp()) {
      dom.btnProfileModal.classList.remove("primary");
      dom.btnProfileModal.textContent = "프로파일 재설치";
    }

    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }

    await handleOAuthCallbackIfPresent();

    if (state.tokens?.accessToken) {
      updateConnectionPill(true, "Spotify 연결 중...");
      pollSpotifyNow();
    }
  }

  init();
})();
