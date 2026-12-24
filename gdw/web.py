# -*- coding: utf-8 -*-
"""관리 화면 웹 서버 (표준 라이브러리만)

  GET  /                 드라이브 변경 감시 화면 (web/index.html)
  GET  /webtoon          웹툰 다운로더 화면 (web/webtoon/index.html)
  GET  /<정적 파일>       web/ 아래 theme.css, style.css, script.js, webtoon/…
  GET  /games            미니게임 화면 (mini/bundle.py가 games/ 폴더로 만듦), /games/covers/… 그림 땅따먹기 표지
  GET  /api/modules      켜진 모듈 {"gdw", "wtm", "mini", "games", "version", "user"}
  POST /api/rpc/<동작>    드라이브 변경 감시 RPC (본문: JSON 컨텍스트)
  GET  /api/wtm/data     웹툰 다운로더 화면 데이터
  POST /api/wtm/action   웹툰 다운로더 동작 (본문: {"action_id", "context"})
  GET  /healthz          상태 확인 (인증 없음, 워커 실행 여부만)
  GET  /login            로그인 화면 (사용자가 없으면 '관리자 계정 만들기')
  GET  /api/auth/state   POST /api/auth/login · setup · logout · password
  GET  /api/users        POST /api/users (추가) · /api/users/password (다른 사용자 비밀번호) · /api/users/delete
  GET  /api/update       화면에서 업데이트: 받을 커밋·진행 상황 (?fetch=1이면 GitHub에서 새로 받아 봄)
  POST /api/update       {"action": "update" | "rollback"} - 관리자만 (gdw/updater.py)
  POST /mcp              MCP 서버 (gdw/mcp.py, Authorization: Bearer MCP_TOKEN) · GET/POST /api/mcp 설정 > MCP

인증: YMPlayer와 같은 로그인 화면 + 서명한 세션 쿠키 (gdw/auth.py). 로그인 안 했으면 화면은 /login으로, API는 401.
RPC는 Content-Type: application/json만 받는다 → 다른 사이트의 폼 전송(CSRF)으로는 호출할 수 없다.
"""
import json
import ipaddress
import logging
import mimetypes
import os
import re
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import auth, config, mcp, service, updater

log = logging.getLogger("gdw.web")
WEB_DIR = os.path.join(config.ROOT, "web")
STATIC = {"/watch": "index.html", "/style.css": "style.css", "/script.js": "script.js",
          "/theme.css": "theme.css", "/shell.js": "shell.js", "/webtoon": "webtoon/index.html", "/webtoon/": "webtoon/index.html",
          "/webtoon/style.css": "webtoon/style.css", "/webtoon/script.js": "webtoon/script.js",
          "/login": "login.html", "/login.js": "login.js",
          # 아이폰·아이패드 [홈 화면에 추가] (앱처럼 전체 화면): 아이콘·매니페스트 - 로그인 전에도
          "/apple-touch-icon.png": "apple-touch-icon.png", "/icon-512.png": "icon-512.png", "/manifest.webmanifest": "manifest.webmanifest",
          "/brunch": "brunch/index.html", "/brunch/style.css": "brunch/style.css", "/brunch/script.js": "brunch/script.js",
          "/settings": "settings.html",   # 설정 화면 (예전 설정 창을 화면으로 - shell.js가 그린다)
          "/credits.json": "credits.json"}   # 설정 > Thanks to (shell.js)
PUBLIC = {"/login", "/login.js", "/theme.css", "/shell.js", "/apple-touch-icon.png", "/icon-512.png", "/manifest.webmanifest", "/healthz", "/api/auth/state", "/api/auth/login", "/api/auth/setup"}
PAGES = {"/", "/index.html", "/watch", "/webtoon", "/webtoon/", "/games", "/games/", "/library3d", "/tgup", "/brunch", "/settings"}  # 로그인 안 했으면 로그인 화면으로 보낼 주소
OFF_PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css">
<link rel="stylesheet" href="theme.css"></head><body data-module=""><main class="gdw-page"><div class="app-off"><h2>{title}: 꺼져 있음</h2>
<p>{note}</p></div></main><script src="shell.js"></script></body></html>"""
MAX_BODY = 2 * 1024 * 1024
# 관람자(role=viewer): 예전 3D 서재 전용 계정. 3D 서재는 따로 떼어낸 프로그램(bookoasis_3d, LIB3D_URL)이라
# 이 프로그램에서는 로그아웃·비밀번호 변경만 하고, 화면은 3D 서재 주소로 보낸다
VIEWER_GET = {"/theme.css", "/shell.js", "/api/modules", "/api/auth/state", "/library3d"}
VIEWER_POST = {"/api/auth/logout", "/api/auth/password"}


THEMES = ("dark", "light", "black", "navy", "auto")
NAV_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
ACCENTS = ("amber", "blue", "green", "purple", "red", "pink", "teal")


def _ui_prefs_path():
    return os.path.join(config.data_dir(), "ui_prefs.json")


def ui_prefs():
    """화면 기본 테마 (YMPlayer 설정 > 화면의 '기본 테마'와 같은 역할). 브라우저마다 따로 고른 테마가 있으면 그게 우선."""
    try:
        with open(_ui_prefs_path(), encoding="utf-8") as f:
            data = json.load(f) or {}
    except (OSError, ValueError):
        data = {}
    return {"theme": data.get("theme") if data.get("theme") in THEMES else "dark",
            "accent": data.get("accent") if data.get("accent") in ACCENTS else "amber",
            "nav": _clean_nav(data.get("nav"))}


def _clean_nav(raw):
    """사이드 메뉴 순서 {"groups": [모듈 id…], "items": {모듈 id: [메뉴 id…]}}. 화면에서 온 값을 믿지 않고 정리한다.
    목록에 없는 메뉴(새로 생긴 게임 등)는 화면이 기본 순서대로 뒤에 붙인다."""
    def ids(values):
        out = []
        for v in values if isinstance(values, list) else []:
            v = str(v)
            if NAV_ID.match(v) and v not in out:
                out.append(v)
        return out[:200]
    raw = raw if isinstance(raw, dict) else {}
    items = raw.get("items") if isinstance(raw.get("items"), dict) else {}
    visible = raw.get("visible") if isinstance(raw.get("visible"), dict) else {}
    return {"groups": [g for g in ids(raw.get("groups")) if g in NAV_GROUPS],
            "items": {k: ids(v) for k, v in items.items() if k in NAV_GROUPS},
            # 사이드 메뉴에 보이기 (설정 > 메뉴) - 없는 묶음은 화면이 기본값(.env MENU_HIDDEN, Plex 스캔은 숨김)으로
            "visible": {k: bool(v) for k, v in visible.items() if k in NAV_GROUPS}}


# 사이드 메뉴 묶음 (web/shell.js MENU의 id) - gdwplex: 드라이브 변경 감시 화면의 Plex 설정을 떼어 낸 묶음
NAV_GROUPS = ("wtm", "gdw", "gdwplex", "tgup", "brunch", "mini", "lib3d")


def module_versions():
    """모듈별 버전 (왼쪽 위 아이콘 배지: 지금 보는 화면의 모듈 버전)."""
    out = {"gdw": service._plugin_version()}
    for key, path, field in (("wtm", ("wtm", "VERSION"), "plugin version"), ("mini", ("mini", "VERSION"), "plugin version"),
                             ("brunch", ("brunch", "VERSION"), "plugin version")):
        try:
            with open(os.path.join(config.ROOT, *path), encoding="utf-8") as f:
                out[key] = str(json.load(f).get(field) or "")
        except (OSError, ValueError):
            out[key] = ""
    return out


# ── 새 버전 확인 (왼쪽 위 아이콘의 업데이트 표시) ──
# GitHub의 VERSION 파일을 6시간마다 한 번 받아 지금 버전과 비교한다. 화면 요청을 기다리게 하지 않도록 백그라운드에서 받고,
# 화면에는 마지막으로 받은 결과만 준다. .env의 UPDATE_CHECK_URL을 비우면(UPDATE_CHECK_URL=) 확인하지 않는다.
DEFAULT_UPDATE_URL = "https://raw.githubusercontent.com/yume-script/bookoasis_assistant/main/VERSION"
UPDATE_CHECK_SEC = 6 * 3600
_update = {"latest": "", "checked_at": 0.0, "error": "", "running": False}


def _version_tuple(v):
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-+]", str(v or "")) if x != "")


def _fetch_latest():
    import threading
    from urllib.request import Request, urlopen

    url = config.env("UPDATE_CHECK_URL", DEFAULT_UPDATE_URL)

    def run():
        try:
            req = Request(url, headers={"User-Agent": "bookoasis_assistant", "Cache-Control": "no-cache"})
            with urlopen(req, timeout=10) as r:
                _update["latest"] = str(json.loads(r.read().decode("utf-8")).get("version") or "")
                _update["error"] = ""
        except Exception as e:  # noqa: BLE001 - 네트워크가 막혀 있어도 화면은 그대로
            _update["error"] = str(e)[:200]
        finally:
            _update["checked_at"] = time.time()
            _update["running"] = False

    if not url or _update["running"]:
        return
    _update["running"] = True
    threading.Thread(target=run, name="gdw_update_check", daemon=True).start()


# ── 외부 알림으로 바로 확인 (Pipedream 등) ──
# Google Drive 변경 알림(예: Pipedream의 'New or Modified Files (Instant)')을 받으면 워커를 깨워 지금 바로
# Drive 변경을 확인하게 한다(wake.flag - 화면의 '지금 확인'과 같음). 무엇이 바뀌었는지는 워커가 평소처럼 직접 확인하므로
# 알림 내용(파일 이름·경로)은 쓰지 않는다. .env의 GDW_WAKE_TOKEN이 있어야 켜진다.
_wake = {"count": 0, "last": 0.0, "from": ""}


def _wake_token_ok(headers):
    """토큰은 머리글로만 (Authorization: Bearer … 또는 X-Wake-Token). 주소 뒤 ?token=은 프록시·접속 기록에 남아서 받지 않는다."""
    import hmac
    expect = config.env("GDW_WAKE_TOKEN", "").strip()
    if not expect:
        return False
    given = (headers.get("Authorization") or "").strip()
    given = given[7:].strip() if given.lower().startswith("bearer ") else (headers.get("X-Wake-Token") or "").strip()
    return bool(given) and hmac.compare_digest(given.encode(), expect.encode())


def wake_watcher(source=""):
    os.makedirs(service.DATA_DIR, exist_ok=True)
    open(service._path("wake.flag"), "w").close()
    _wake["count"] += 1
    _wake["last"] = time.time()
    _wake["from"] = source[:80]


def update_info():
    """{"current", "latest", "available", "checked_at", "error"} - 확인할 때가 됐으면 백그라운드로 다시 받는다"""
    if time.time() - _update["checked_at"] > UPDATE_CHECK_SEC:
        _fetch_latest()
    cur = service._plugin_version()
    latest = _update["latest"]
    return {"current": cur, "latest": latest, "checked_at": _update["checked_at"], "error": _update["error"],
            "available": bool(latest and _version_tuple(latest) > _version_tuple(cur))}


def modules():
    # 웹툰 다운로더가 이 프로그램의 기본 모듈 (드라이브 변경 감시는 필요할 때 켜는 부가 모듈)
    # 드라이브 변경 감시는 리눅스 전용(경로를 /로 시작하는 리눅스 경로로 다루고, 실시간 감지는 inotify) -
    # 윈도우에서는 기본으로 끈다
    gdw = config.env_bool("GDW_ENABLED", os.name != "nt")
    # gdwplx: 드라이브 변경 감시의 Plex 설정 메뉴와 Plex 스캔 (드라이브 변경 감시가 켜져 있을 때만, 기본 끔)
    return {"wtm": config.env_bool("WTM_ENABLED", True), "gdw": gdw,
            "gdwplx": gdw and config.plex_enabled(), "mini": config.env_bool("MINI_ENABLED", True),
            # 텔레그램 자동 올리기: 따로 설치하는 프로그램(tgup)이 되었다 - TGUP_URL이 있을 때만 메뉴가 그 주소로
            "tgup": bool(tgup_url()),
            # 브런치 EPUB 받기 (brunch.co.kr 브런치북·글 -> EPUB, 보관함에 넣으면 바로 스캔). 기본 켬 - 받기를 누를 때만 일함
            "brunch": config.env_bool("BRUNCH_ENABLED", True),
            "lib3d": bool(lib3d_url()),
            "settings": True}   # 설정 화면 (늘 켜짐)


def hidden_menus():
    """사이드바에서 숨길 메뉴 (MENU_HIDDEN, 쉼표 - 기본 brunch). 기능은 그대로 켜져 있고 주소(/brunch)로 직접 들어가면 쓸 수 있다.
    다시 보이게 하려면 .env에 MENU_HIDDEN= (빈 값)"""
    return [x.strip() for x in config.env("MENU_HIDDEN", "brunch").split(",") if x.strip()]


def tgup_url():
    """텔레그램 자동 올리기 주소 (따로 설치하는 tgup - https://github.com/yume-script/tgup). 비우면 메뉴 없음"""
    return config.env("TGUP_URL", "").strip().rstrip("/")


def lib3d_url():
    """BookOasis 3D 서재 주소 (따로 설치하는 bookoasis_3d - 사이드바 메뉴가 이 주소로 이어진다, 비우면 메뉴 없음)"""
    url = config.env("LIB3D_URL", "").strip().rstrip("/")
    return url + "/library3d" if url and not url.endswith("/library3d") else url


def _ip_list(text):
    out = []
    for part in re.split(r"[\s,;]+", str(text or "")):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            log.warning("TRUSTED_PROXIES의 '%s'은(는) IP/대역이 아니라서 뺍니다", part)
    return out


def trusted_proxies():
    """X-Forwarded-For를 믿을 리버스 프록시 (.env TRUSTED_PROXIES, 쉼표로 여럿·대역 가능). 기본은 이 컴퓨터(127.0.0.1, ::1)"""
    raw = config.env("TRUSTED_PROXIES", None)
    return _ip_list("127.0.0.1,::1" if raw is None else raw)


def _in(ip, nets):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if getattr(addr, "ipv4_mapped", None):
        addr = addr.ipv4_mapped
    return any(addr in n for n in nets)


def client_ip(peer, forwarded, nets=None):
    """실제 손님 IP: 바로 붙은 쪽(peer)이 믿는 프록시일 때만 X-Forwarded-For를 오른쪽부터 보며 믿는 프록시가 아닌 첫 주소.
    믿지 않는 곳에서 온 X-Forwarded-For는 무시한다 (아무나 머리글을 바꿔 로그인 제한을 피하지 못하게)."""
    nets = trusted_proxies() if nets is None else nets
    ip = peer or "?"
    if not _in(ip, nets):
        return ip
    for hop in reversed([h.strip() for h in str(forwarded or "").split(",") if h.strip()]):
        if not _in(hop, nets):
            try:
                return str(ipaddress.ip_address(hop))
            except ValueError:
                return ip   # 이상한 값이면 프록시 주소로 (모두 한 묶음으로 제한된다)
    return ip


class Handler(BaseHTTPRequestHandler):
    server_version = "bookoasis_assistant"
    timeout = 30   # 요청을 아주 느리게 보내며 연결(스레드)을 붙잡아 두지 못하게
    svc = None  # make_server에서 지정 (드라이브 변경 감시를 끄면 None)

    def log_message(self, fmt, *args):  # 접근 로그는 디버그로만 (화면이 15초마다 상태를 묻는다)
        log.debug("%s - %s", self.address_string(), fmt % args)

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if "Cache-Control" not in (extra or {}):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if "X-Frame-Options" not in (extra or {}):
            self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):  # 브라우저가 응답 전에 닫음(새로고침·탭 닫기) - 무시
                self.close_connection = True

    def _user(self):
        """로그인한 사용자 (세션 쿠키), 아니면 None"""
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie") or "")
        except Exception:
            return None
        morsel = cookie.get(auth.COOKIE)
        return auth.mark_online(auth.user_from_token(morsel.value)) if morsel else None

    def _deny(self, path):
        if path in PAGES and self.command in ("GET", "HEAD"):
            page = path.strip("/").split("/")[0].replace("index.html", "")
            return self._send(302, b"", extra={"Location": "login" + ("#" + page if page else "")})  # 로그인 뒤 이 화면으로
        self._send(401, {"success": False, "error": "로그인이 필요합니다.", "login": True})

    def _session_cookie(self, user, remember):
        """Set-Cookie 값. https 뒤(리버스 프록시)면 Secure도 붙인다."""
        parts = [f"{auth.COOKIE}={auth.make_token(user, remember)}", "Path=/", "HttpOnly", "SameSite=Lax"]
        if remember:
            parts.append(f"Max-Age={auth.REMEMBER_SEC}")
        if (self.headers.get("X-Forwarded-Proto") or "").lower() == "https":
            parts.append("Secure")
        return "; ".join(parts)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            return self._send(200, {"ok": True, "worker": service._worker_alive() if self.svc else None})
        if path == "/api/gdw/wake":
            return self._wake()
        if path == "/mcp":  # Streamable HTTP의 서버→클라이언트 SSE 스트림은 쓰지 않는다
            return self._send(405, {"success": False, "error": "MCP는 POST만 받습니다."}, extra={"Allow": "POST"})
        user = self._user()
        if path == "/api/auth/state":
            return self._send(200, {"success": True, "setup": auth.needs_setup(), "ui": ui_prefs(),
                                    "version": service._plugin_version(), "user": auth.public_user(user) if user else None})
        if path == "/login" and user:
            return self._send(302, b"", extra={"Location": "./"})
        if not user and path not in PUBLIC:
            return self._deny(path)
        if user and not auth.is_admin(user):   # 관람자: 3D 서재(따로 설치한 bookoasis_3d)로
            if path in PAGES:
                return self._viewer_page()
            if path not in VIEWER_GET:
                return self._send(403, {"success": False, "error": "관람자 계정은 이 화면을 쓸 수 없습니다 (3D 서재는 따로 설치한 프로그램)."})
        if path == "/api/users":
            return self._send(200, {"success": True, "users": [auth.public_user(u) for u in auth.load_users()]})
        if path == "/api/update":
            from urllib.parse import parse_qs
            q = parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            return self._send(200, updater.status(fetch=(q.get("fetch") or [""])[0] == "1"))
        if path == "/api/mcp":
            return self._send(200, {"success": True, "enabled": mcp.enabled(), "token": mcp.token(),
                                    "overridden": bool(config.overridden(["MCP_TOKEN"]))})
        mods = modules()
        if path == "/api/modules":
            info = dict(mods, version=service._plugin_version(), versions=module_versions(), ui=ui_prefs(), lib3d_url=lib3d_url(), tgup_url=tgup_url(),
                        hidden_menus=hidden_menus(),
                        user=user["username"], role=auth.role_of(user), windows=os.name == "nt", update=update_info())
            if not auth.is_admin(user):   # 관람자에게는 3D 서재만 켜진 것으로
                info = {k: (v if k == "lib3d" else False) if isinstance(v, bool) else v for k, v in info.items()}
                info.pop("update", None)
                return self._send(200, info)
            if mods["mini"]:
                from mini import bundle
                info["games"] = bundle.menu()
            return self._send(200, info)
        if path == "/games" or path.startswith("/games/"):
            return self._games(path, mods)
        if path == "/api/wtm/data":
            if not mods["wtm"]:
                return self._send(404, {"success": False, "error": "웹툰 다운로더가 꺼져 있습니다 (WTM_ENABLED)."})
            from wtm import service as wtm_service
            return self._send(200, wtm_service.dashboard())
        if path == "/api/wtm/hourly":   # 시간대별 예약·실제 다운로드 수 (?range=24h|today|yesterday|7d)
            if not mods["wtm"]:
                return self._send(404, {"success": False, "error": "웹툰 다운로더가 꺼져 있습니다 (WTM_ENABLED)."})
            from urllib.parse import parse_qs
            rng = (parse_qs(self.path.partition("?")[2]).get("range") or ["24h"])[0]
            from wtm import hourly_stats
            try:
                return self._send(200, dict(hourly_stats.report(rng), success=True))
            except Exception as e:  # noqa: BLE001
                log.exception("시간대별 다운로드 계산 실패")
                return self._send(500, {"success": False, "error": str(e)})
        if path == "/api/wtm/plan":   # 기다무 하루 계획표 (켜져 있지 않으면 미리 보기)
            if not mods["wtm"]:
                return self._send(404, {"success": False, "error": "웹툰 다운로더가 꺼져 있습니다 (WTM_ENABLED)."})
            from wtm import daily_plan, hourly_stats
            try:
                return self._send(200, dict(daily_plan.report(hourly_stats._cfg()), success=True))
            except Exception as e:  # noqa: BLE001
                log.exception("기다무 하루 계획 계산 실패")
                return self._send(500, {"success": False, "error": str(e)})
        if path.startswith("/api/brunch"):
            return self._brunch("GET", path, None, mods)
        if path == "/brunch" and not mods["brunch"]:
            return self._send(200, OFF_PAGE.format(title="브런치 EPUB 받기", note=".env에 <code>BRUNCH_ENABLED=true</code>를 넣고 다시 시작하세요.").encode(), "text/html; charset=utf-8")
        if path == "/tgup":   # 예전 주소·북마크: 따로 설치한 텔레그램 자동 올리기(tgup)로
            if tgup_url():
                return self._send(302, b"", extra={"Location": tgup_url() + "/"})
            return self._send(200, OFF_PAGE.format(title="텔레그램 자동 올리기", note="텔레그램 자동 올리기는 따로 설치하는 프로그램이 되었습니다 "
                                                   "(<a href=\"https://github.com/yume-script/tgup\">tgup</a> - 규칙·텔레그램 세션은 "
                                                   "<code>tools/migrate_from_boa.py</code>로 옮깁니다). "
                                                   "설치한 뒤 .env에 <code>TGUP_URL=http://서버:5933</code>을 넣으면 메뉴가 그쪽으로 이어집니다.").encode(),
                              "text/html; charset=utf-8")
        if path == "/library3d":   # 예전 주소·북마크: 따로 설치한 3D 서재로
            if lib3d_url():
                return self._send(302, b"", extra={"Location": lib3d_url()})
            return self._send(200, OFF_PAGE.format(title="BookOasis 3D 서재", note="3D 서재는 따로 설치하는 프로그램이 되었습니다 "
                                                   "(<a href=\"https://github.com/yume-script/bookoasis_3d\">bookoasis_3d</a>). "
                                                   "설치한 뒤 .env에 <code>LIB3D_URL=http://서버:5932</code>를 넣으면 메뉴가 그쪽으로 이어집니다.").encode(),
                              "text/html; charset=utf-8")
        if path in ("/", "/index.html"):  # 첫 화면: 웹툰 다운로더 → 드라이브 변경 감시 → 미니게임 순으로 켜진 것
            first = next((p for k, p in (("wtm", "webtoon"), ("gdw", "watch"), ("mini", "games")) if mods[k]), None)
            if first:
                return self._send(302, b"", extra={"Location": first})
            return self._send(200, OFF_PAGE.format(title="웹툰 다운로더", note=".env에 <code>WTM_ENABLED=true</code>를 넣고 다시 시작하세요.").encode(), "text/html; charset=utf-8")
        if path == "/watch" and not mods["gdw"]:
            return self._send(200, OFF_PAGE.format(title="드라이브 변경 감시", note=(
                "드라이브 변경 감시는 리눅스 전용이라 윈도우에서는 사용할 수 없습니다." if os.name == "nt"
                else ".env에 <code>GDW_ENABLED=true</code>를 넣고 다시 시작하세요.")).encode(), "text/html; charset=utf-8")
        if path in ("/webtoon", "/webtoon/") and not mods["wtm"]:
            return self._send(200, OFF_PAGE.format(title="웹툰 다운로더", note=".env에 <code>WTM_ENABLED=true</code>를 넣고 다시 시작하세요.").encode(), "text/html; charset=utf-8")
        if path == "/webtoon/":
            return self._send(302, b"", extra={"Location": "/webtoon"})
        name = STATIC.get(path)
        if not name:
            return self._send(404, {"success": False, "error": "없는 주소입니다."})
        try:
            with open(os.path.join(WEB_DIR, name), "rb") as handle:
                data = handle.read()
        except OSError:
            return self._send(404, {"success": False, "error": "파일이 없습니다."})
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, data, ctype)

    def _brunch(self, method, path, body, mods):
        """브런치 EPUB 받기 API (brunch/service.py)"""
        if not mods.get("brunch"):
            return self._send(404, {"success": False, "error": "브런치 EPUB 받기가 꺼져 있습니다 (BRUNCH_ENABLED)."})
        from urllib.parse import parse_qs, quote
        from brunch import service as brunch_service
        try:
            if method == "GET":
                query = {k: v[0] for k, v in parse_qs(self.path.partition("?")[2]).items()}
                res = brunch_service.api_get(path, query)
            else:
                res = brunch_service.api_post(path, body)
        except brunch_service.ApiError as e:
            return self._send(e.status, {"success": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            log.exception("브런치 요청 실패: %s", path)
            return self._send(500, {"success": False, "error": str(e)})
        if isinstance(res, tuple):   # (bytes, content-type, 파일 이름) - EPUB 내려받기
            name = res[2]
            stem, ext = os.path.splitext(name)
            ascii_name = (re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_.") or "brunch") + ext   # 옛 브라우저용 (한글은 filename*)
            return self._send(200, res[0], res[1], extra={
                "Content-Disposition": "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (ascii_name, quote(name))})
        return self._send(200, res)

    def _games(self, path, mods):
        if not mods["mini"]:
            return self._send(200, OFF_PAGE.format(title="미니게임", note=".env에 <code>MINI_ENABLED=true</code>를 넣고 다시 시작하세요.").encode(), "text/html; charset=utf-8")
        from mini import bundle
        if path in ("/games", "/games/"):
            if path == "/games/":
                return self._send(302, b"", extra={"Location": "/games"})
            return self._send(200, bundle.page().encode("utf-8"), "text/html; charset=utf-8")
        if path == "/games/covers/list.json":  # 그림 땅따먹기: covers 폴더의 그림 목록
            return self._send(200, bundle.list_covers())
        if path.startswith("/games/covers/"):
            from urllib.parse import unquote
            real = bundle.cover_path(unquote(path[len("/games/covers/"):]))
            if not real:
                return self._send(404, {"success": False, "error": "없는 그림입니다."})
            try:
                with open(real, "rb") as handle:
                    data = handle.read()
            except OSError:
                return self._send(404, {"success": False, "error": "그림을 읽을 수 없습니다."})
            ctype = mimetypes.guess_type(real)[0] or "application/octet-stream"
            return self._send(200, data, ctype, extra={"Cache-Control": "max-age=3600"})
        return self._send(404, {"success": False, "error": "없는 주소입니다."})

    def _viewer_page(self):
        """관람자 계정이 이 프로그램을 열면: 3D 서재 주소로 (없으면 안내)"""
        if lib3d_url():
            return self._send(302, b"", extra={"Location": lib3d_url()})
        return self._send(200, OFF_PAGE.format(title="BookOasis 3D 서재", note="관람자 계정은 3D 서재 전용입니다. 3D 서재는 따로 설치한 프로그램에서 엽니다.").encode(),
                          "text/html; charset=utf-8")

    def _wake(self):
        """POST|GET /api/gdw/wake - Authorization: Bearer <GDW_WAKE_TOKEN> (또는 X-Wake-Token 머리글). 본문은 읽고 버린다."""
        try:
            length = min(int(self.headers.get("Content-Length") or 0), MAX_BODY)
            if length:
                self.rfile.read(length)
        except (ValueError, OSError):
            pass
        if not config.env("GDW_WAKE_TOKEN", "").strip():
            return self._send(404, {"success": False, "error": "외부 알림 받기가 꺼져 있습니다 (.env의 GDW_WAKE_TOKEN)."})
        if not _wake_token_ok(self.headers):
            if "token=" in self.path.partition("?")[2]:
                return self._send(401, {"success": False, "error": "토큰은 주소(?token=)가 아니라 머리글 Authorization: Bearer <토큰>으로 보내세요 "
                                                                    "(주소에 넣으면 프록시·접속 기록에 남습니다)."})
            return self._send(401, {"success": False, "error": "토큰이 맞지 않습니다."})
        if not modules()["gdw"]:
            return self._send(404, {"success": False, "error": "드라이브 변경 감시가 꺼져 있습니다 (GDW_ENABLED)."})
        wake_watcher(self.headers.get("User-Agent") or "")
        return self._send(200, {"success": True, "message": "드라이브 변경을 지금 확인합니다.", "count": _wake["count"]})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/mcp":
            return self._mcp()
        if path == "/api/gdw/wake":
            return self._wake()
        user = self._user()
        if not user and path not in PUBLIC:
            return self._deny(path)
        if user and not auth.is_admin(user) and path not in VIEWER_POST:
            return self._send(403, {"success": False, "error": "관람자 계정은 할 수 없는 일입니다."})
        if not path.startswith(("/api/rpc/", "/api/auth/", "/api/users", "/api/brunch/")) and path not in ("/api/wtm/action", "/api/ui-prefs", "/api/mcp", "/api/update"):
            return self._send(404, {"success": False, "error": "없는 주소입니다."})
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return self._send(415, {"success": False, "error": "Content-Type은 application/json이어야 합니다."})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY:
            return self._send(413, {"success": False, "error": "요청이 너무 큽니다."})
        try:
            context = json.loads(self.rfile.read(length) or b"{}") if length else {}
        except ValueError:
            return self._send(400, {"success": False, "error": "JSON 형식이 아닙니다."})
        if not isinstance(context, dict):
            return self._send(400, {"success": False, "error": "JSON 객체를 보내세요."})
        if path.startswith(("/api/auth/", "/api/users")):
            return self._auth_post(path, context, user)
        if path.startswith("/api/brunch/"):
            return self._brunch("POST", path, context, modules())
        if path == "/api/update":   # 설정 > 정보: 지금 업데이트 / 이전 버전으로 (관람자는 위에서 막힘)
            try:
                updater.start(str(context.get("action") or "update"))
            except RuntimeError as e:
                return self._send(400, {"success": False, "error": str(e)})
            return self._send(200, {"success": True, "started": True})
        if path == "/api/mcp":  # 설정 > MCP: 토큰 만들기 / 끄기
            if config.overridden(["MCP_TOKEN"]):
                return self._send(400, {"success": False, "error": "MCP_TOKEN이 실제 환경변수로 지정돼 있어 화면에서 바꿀 수 없습니다."})
            if context.get("action") == "disable":
                mcp.disable()
            else:
                mcp.new_token()
            return self._send(200, {"success": True, "enabled": mcp.enabled(), "token": mcp.token()})
        if path == "/api/ui-prefs":  # 설정 > 화면: 기본 테마 / 설정 > 메뉴: 사이드 메뉴 순서 (보낸 항목만 바꾼다)
            prefs = ui_prefs()
            if context.get("theme") in THEMES:
                prefs["theme"] = context["theme"]
            if context.get("accent") in ACCENTS:
                prefs["accent"] = context["accent"]
            if "nav" in context:
                prefs["nav"] = _clean_nav(context.get("nav"))
            os.makedirs(config.data_dir(), exist_ok=True)
            tmp = _ui_prefs_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(prefs, f)
            config.replace_file(tmp, _ui_prefs_path())
            return self._send(200, {"success": True, "ui": prefs})
        if path == "/api/wtm/action":
            if isinstance(context.get("gz"), str):  # 큰 요청(쿠키 JSON 등)은 화면이 gzip+base64로 줄여 보낸다 (프록시 크기 제한 회피)
                try:
                    import base64
                    import gzip
                    raw = gzip.decompress(base64.b64decode(context["gz"]))
                    if len(raw) > MAX_BODY * 4:
                        return self._send(413, {"success": False, "error": "요청이 너무 큽니다."})
                    context = json.loads(raw)
                except (ValueError, OSError, EOFError):
                    return self._send(400, {"success": False, "error": "압축된 요청을 읽지 못했습니다."})
                if not isinstance(context, dict):
                    return self._send(400, {"success": False, "error": "JSON 객체를 보내세요."})
            if not modules()["wtm"]:
                return self._send(404, {"success": False, "error": "웹툰 다운로더가 꺼져 있습니다 (WTM_ENABLED)."})
            from wtm import service as wtm_service
            ctx = context.get("context") if isinstance(context.get("context"), dict) else {}
            return self._send(200, wtm_service.action(context.get("action_id"), ctx))
        if self.svc is None:
            return self._send(404, {"success": False, "error": "드라이브 변경 감시가 꺼져 있습니다 (GDW_ENABLED)."})
        result = self.svc.dispatch(path[len("/api/rpc/"):], context)
        self._send(200, result)


    def _mcp(self):
        """MCP (Streamable HTTP, 상태 없음): Bearer 토큰으로만 들어온다 (세션 쿠키 아님)."""
        if not mcp.enabled():
            return self._send(404, {"success": False, "error": "MCP가 꺼져 있습니다 (설정 > MCP에서 토큰을 만드세요)."})
        if not mcp.authorized(self.headers.get("Authorization")):
            return self._send(401, {"success": False, "error": "MCP 토큰이 필요합니다."},
                              extra={"WWW-Authenticate": 'Bearer realm="bookoasis_assistant"'})
        origin = self.headers.get("Origin")
        if origin and origin.split("://", 1)[-1] != (self.headers.get("Host") or ""):
            return self._send(403, {"success": False, "error": "다른 사이트에서 온 요청입니다."})  # DNS 리바인딩 방지
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"null") if 0 < length <= MAX_BODY else None
        except ValueError:
            body = None
        if body is None:
            return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
        code, reply = mcp.handle(body, modules(), self.svc)
        if reply is None:
            return self._send(code, b"", "text/plain; charset=utf-8")
        self._send(code, reply)

    def _auth_post(self, path, body, user):
        """로그인/로그아웃/첫 관리자/비밀번호/사용자 관리 (YMPlayer와 같은 동작)"""
        ok = lambda data=None: self._send(200, dict({"success": True}, **(data or {})))  # noqa: E731
        fail = lambda code, msg: self._send(code, {"success": False, "error": msg})  # noqa: E731
        try:
            if path == "/api/auth/login":
                ip = client_ip(self.client_address[0] if self.client_address else "?", self.headers.get("X-Forwarded-For"))
                if auth.throttled(ip):
                    return fail(429, "로그인 실패가 너무 많습니다. 10분 뒤에 다시 시도하세요.")
                found = auth.verify_password(body.get("username"), str(body.get("password") or ""))
                if not found:
                    auth.record_failure(ip)
                    time.sleep(0.5)  # 무작위 대입을 느리게
                    return fail(401, "아이디 또는 비밀번호가 틀렸습니다.")
                auth.clear_failures(ip)
                return self._send(200, {"success": True, "user": auth.public_user(found)},
                                  extra={"Set-Cookie": self._session_cookie(found, bool(body.get("remember")))})
            if path == "/api/auth/setup":  # 사용자가 하나도 없을 때만: 첫 관리자 만들기
                if not auth.needs_setup():
                    return fail(403, "이미 관리자 계정이 있습니다.")
                auth.create_user(body.get("username"), str(body.get("password") or ""), first=True)
                found = auth.find_user(body.get("username"))
                return self._send(200, {"success": True, "user": auth.public_user(found)},
                                  extra={"Set-Cookie": self._session_cookie(found, bool(body.get("remember")))})
            if path == "/api/auth/logout":
                return self._send(200, {"success": True},
                                  extra={"Set-Cookie": f"{auth.COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"})
            if path == "/api/auth/password":  # 내 비밀번호 바꾸기: 다른 기기의 로그인은 끊기고 이 기기는 새 쿠키
                key = "pw:" + user["username"].lower()   # 쿠키를 훔친 사람이 지금 비밀번호를 무작위로 맞혀 보지 못하게
                if auth.throttled(key):
                    return fail(429, "비밀번호 확인 실패가 너무 많습니다. 10분 뒤에 다시 시도하세요.")
                if not auth.verify_password(user["username"], str(body.get("current") or "")):
                    auth.record_failure(key)
                    time.sleep(0.5)
                    return fail(400, "지금 비밀번호가 틀렸습니다.")
                auth.clear_failures(key)
                changed = auth.set_password(user["username"], str(body.get("new") or ""))
                return self._send(200, {"success": True}, extra={"Set-Cookie": self._session_cookie(changed, True)})
            if path == "/api/users":
                return ok({"user": auth.create_user(body.get("username"), str(body.get("password") or ""),
                                                    role=body.get("role") or "admin", adult=bool(body.get("adult")))})
            if path == "/api/users/role":   # 권한 바꾸기: admin | viewer(3D 서재만), adult(관람자의 성인 층)
                return ok({"user": auth.set_role(body.get("username"), body.get("role"), bool(body.get("adult")), acting=user["username"])})
            if path == "/api/users/password":
                auth.set_password(body.get("username"), str(body.get("password") or ""))
                return ok()
            if path == "/api/users/delete":
                auth.delete_user(body.get("username"), acting=user["username"])
                return ok()
        except auth.AuthError as error:
            return fail(400, str(error))
        return fail(404, "없는 주소입니다.")


def make_server(svc, host, port):
    handler = type("GdwHandler", (Handler,), {"svc": svc})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    _fetch_latest()   # 새 버전 확인을 미리 시작 (첫 화면부터 업데이트 표시가 나오게)
    return server
