# -*- coding: utf-8 -*-
"""
카카오페이지 다운로드 파이프라인
--------------------------------
네이버 쪽(pipeline.py)과 같은 저장 규칙을 그대로 쓴다.
- 시리즈 폴더: <KAKAO_DOWNLOAD_ROOT>/<제목> (<series_id>)/
- 회차 파일:   <제목> 0001화#<장수>.zip  (+ ComicInfo.xml, 표지 첫 페이지 옵션)
- series.json / kavita.yaml(code: KKP<series_id>) 동일 옵션으로 생성
- 이미지는 로컬 임시 폴더(<TEMP_DOWNLOAD_ROOT>/kakao/...)에 받은 뒤 압축해서 옮김

받는 회차: 로그인 계정으로 볼 수 있는 회차(무료 / 이미 대여·소장한 회차).
KAKAO_USE_WAITFREE를 켜면 볼 수 없는 회차 중 기다무 가능한 가장 앞 회차에
대여권을 1장 사용해 받는다(작품당 실행 1회에 1장까지). 유료 구매는 하지 않는다.
"""
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import discord_notify, downloader, kakao_api, kavita_yaml, state_store as ss

PLATFORM = "kakao"
# 1.16.0은 작품 HTML에서 정보를 읽어 제목이 깨지고(문자셋 오판) 표지가 사이트
# 기본 로고로 저장됐다. 이 값보다 낮은 레코드는 다음 실행 때 API로 다시 채운다.
INFO_VERSION = 3
# 예약(자동) 실행에서 볼 수 없는 회차가 이만큼 연달아 나오면 그 작품은 멈춘다
# (유료 구간에서 회차마다 요청을 보내지 않기 위함).
MAX_CONSECUTIVE_LOCKED = 3



def _low_prio(fn):
    """백그라운드 작업 스레드를 낮은 CPU 우선순위로 실행(웹서버 응답 우선)."""
    def _wrapped(*a, **kw):
        try:
            downloader.lower_thread_priority(10)
        except Exception:  # noqa: BLE001
            pass
        return fn(*a, **kw)
    return _wrapped

def _num(cfg, key, default):
    try:
        return type(default)(cfg.get(key, default))
    except (TypeError, ValueError):
        return default


def kakao_root(cfg):
    return (cfg.get("KAKAO_DOWNLOAD_ROOT") or "").strip() or ss.KAKAO_DOWNLOAD_DEFAULT_DIR


def kakao_novel_root(cfg):
    return ((cfg.get("KAKAO_NOVEL_DOWNLOAD_ROOT") or "").strip()
            or os.path.join(ss.DATA_DIR, "kakao_novels"))


def novel_enabled(cfg):
    v = cfg.get("KAKAO_NOVEL_ENABLE", False)
    return v if isinstance(v, bool) else str(v).lower() in ("1", "true", "on", "yes")


def series_root(cfg, t):
    """웹툰은 카카오 웹툰 경로, 웹소설은 웹소설 전용 경로."""
    return kakao_novel_root(cfg) if _is_novel(t) else kakao_root(cfg)


def yaml_platform(t):
    return "kakao_novel" if _is_novel(t) else PLATFORM


def kakao_temp_root(cfg):
    return os.path.join(ss.temp_root(cfg), "kakao")


def build_session_from_cfg(cfg):
    return kakao_api.build_session(cfg.get("KAKAO_COOKIE"),
                                   timeout=_num(cfg, "REQUEST_TIMEOUT_SECONDS", 15))


# ── 여러 계정 ──
# 계정 1 = KAKAO_COOKIE, 추가 계정 = KAKAO_COOKIE_2~5. 작품마다 계정 1로 받은 뒤, 아직 잠긴 회차가 남아 있으면
# 추가 계정으로 차례로 다시 시도한다(이미 받은 회차는 건너뛰므로 남은 유료 회차만). 계정마다 자기 기다무 대여권·
# 보유 대여권·구매 회차를 쓴다. 기다무 사용 시각은 작품×계정별로 기록한다.
EXTRA_COOKIE_KEYS = ("KAKAO_COOKIE_2", "KAKAO_COOKIE_3", "KAKAO_COOKIE_4", "KAKAO_COOKIE_5")


def accounts(cfg):
    """[(계정 번호, 쿠키)] - 쿠키가 비었거나 앞 계정과 같은 쿠키는 빠진다."""
    out, seen = [], set()
    for n, key in enumerate(("KAKAO_COOKIE",) + EXTRA_COOKIE_KEYS, start=1):
        raw = (cfg.get(key) or "").strip()
        h = kakao_api._cookie_hash(raw)
        if raw and h not in seen:
            seen.add(h)
            out.append((n, raw))
    return out


def extra_accounts(cfg):
    return [(n, c) for n, c in accounts(cfg) if n > 1]


def account_cfg(cfg, cookie):
    return dict(cfg, KAKAO_COOKIE=cookie)


def _prefixed(log, n):
    """작품과 상관없는 계정 단위 로그 (토큰 연장, 구매 목록 등)"""
    return lambda msg: log("[카카오:계정%d] %s" % (n, msg))


def _title_log(log, cfg, t, account):
    """작품 로그 앞머리: [카카오웹툰:계정1] / [카카오웹소설:계정2] (로그인 쿠키가 없으면 계정 없이)"""
    tag = "카카오웹소설" if _is_novel(t) else "카카오웹툰"
    if account != 1 or (cfg.get("KAKAO_COOKIE") or "").strip():
        tag += ":계정%d" % account
    return lambda msg: log("[%s] %s" % (tag, msg))


def _ticket_at(t, account):
    """이 계정이 이 작품에서 기다무 대여권을 마지막으로 쓴 시각"""
    if account == 1:
        return float(t.get("last_ticket_at") or 0)
    return float((t.get("ticket_at_acc") or {}).get(str(account)) or 0)


def _ticket_patch(sid, t, account, stamp):
    """기다무 사용(또는 다시 볼) 시각 기록용 작품 정보 패치"""
    if account == 1:
        return {"last_ticket_at": stamp}
    cur = ss.get_kakao_title(sid) or t
    return {"ticket_at_acc": dict(cur.get("ticket_at_acc") or t.get("ticket_at_acc") or {}, **{str(account): stamp})}


def _waitfree_backoff(t):
    """대여권을 못 썼을 때 기록할 시각: 실제 충전 시각을 모르므로 최대 1시간 뒤 다시 본다"""
    return time.time() - waitfree_period(t) + min(waitfree_period(t), 3600)


def _locked_patch(t, locked, only, incremental):
    """'잠긴 회차가 남았는지' 기록. 선택 회차 다운로드(고른 회차만 봄)는 건드리지 않고, 새 회차만 본 빠른 확인은
    잠긴 회차를 새로 봤을 때만 켠다 - 예전엔 선택 회차 다운로드가 '없음'으로 덮어써 기다무 확인에서 빠졌다."""
    if only is not None:
        return {}
    if incremental:
        return {"has_locked": True} if locked else {}
    return {"has_locked": bool(locked)}


def _repair_has_locked_once(log=print):
    """한 번만: 선택 회차 다운로드 버그로 '잠긴 회차 없음'이 잘못 기록된 기다무 작품을 다시 대상으로 (전체 회차 수가
    받은 마지막 회차보다 많으면). 다음 기다무 확인이 회차 목록을 보고 실제 값으로 다시 기록한다."""
    if ss.load_job_state().get("repaired_has_locked_v1"):
        return 0
    fix = {}
    for sid, t in ss.load_kakao_titles().items():
        if (t.get("waitfree") and not t.get("has_locked") and t.get("last_downloaded_no") is not None
                and int(t.get("episode_count") or 0) > int(t.get("last_downloaded_no") or 0) + 1):
            fix[sid] = {"has_locked": True}
    if fix:
        ss.upsert_kakao_title(fix)
        log("카카오 기다무: '잠긴 회차 없음'으로 잘못 기록된 기다무 작품 %d개를 다시 확인 대상으로 돌렸습니다" % len(fix))
    ss.save_job_state({"repaired_has_locked_v1": True})
    return len(fix)


def _adult_hashes(t):
    hashes = list(t.get("adult_block_hashes") or [])
    if t.get("adult_block_hash"):
        hashes.append(t["adult_block_hash"])
    return hashes


def _series_json_meta(t, sid):
    genre = t.get("genre") or ""
    return {
        "author": t.get("author") or "",
        "publisher": "카카오페이지",
        "summary": t.get("synopsis") or "",
        "link": "https://page.kakao.com/content/%s" % sid,
        "genre": genre,
        "tags": genre,
        "release_date": t.get("release_date") or "",
        "cover_image_url": t.get("thumbnail") or "",
    }


def _comicinfo_meta(t, ep, sid):
    return {
        "series": t.get("title"),
        "sub_title": ep.get("subtitle"),
        "summary": t.get("synopsis") or None,
        "writer": t.get("author") or None,
        "genre": t.get("genre") or None,
        "web": "https://page.kakao.com/content/%s" % sid,
        "age_rating": "Adults Only 18+" if t.get("adult") else None,
    }


def _info_patch(info):
    patch = {}
    for k in ("title", "thumbnail", "cover_url", "synopsis", "author", "genre", "release_date",
              "category"):
        if info.get(k):
            patch[k] = info[k]
    if info.get("title"):
        patch["info_version"] = INFO_VERSION
    patch["adult"] = bool(info.get("adult"))
    patch["status"] = "완결" if info.get("finished") else "연재"
    # kavita.yaml(build_data)가 쓰는 필드 이름에 맞춰 둔다
    if info.get("author"):
        patch["info_writers"] = [a.strip() for a in info["author"].split(",") if a.strip()]
    if info.get("genre"):
        patch["tags"] = [info["genre"]]
    patch["info_fetched_at"] = time.time()
    return patch


# 파일 번호 규칙 버전. "subtitle" = 회차 제목의 "N화" 번호(1.18.5~).
# 그 전 버전은 사이트 순번(order_value)을 썼기 때문에, 트레일러가 1번인 작품은
# 실제 1화가 0002화로 저장됐다. 버전이 다르면 기존 파일 이름을 새 번호로 바꾼다.
EP_NUMBERING = "subtitle2"
# "subtitle"(1.18.5~1.27.0): 회차 제목의 마지막 "N화" - "208화 (외전 8화)"가 8로 잡히는 문제가
# 있어 "subtitle2"(첫 번째 "N화", 작품 제목 접두어 제외)로 바꿨다. 예전 번호 파일은 자동 이름 변경.
INCREMENTAL_FULL_EVERY = 7 * 24 * 3600   # 새 회차만 받는 빠른 확인을 쓰더라도 일주일에 1번은 전체 목록 확인


def _renumber_existing_files(root, title, sid, episodes, folder_zero_fill=4, log=print, old_map=None):
    """예전(사이트 순번) 번호로 저장된 회차 파일을 회차 제목 번호로 이름 변경.
    번호끼리 겹칠 수 있으므로(2->1, 3->2 ...) 임시 이름을 거쳐 2단계로 바꾼다."""
    series_dir = downloader.title_dir(root, title, sid)
    if not os.path.isdir(series_dir):
        return 0
    zf = int(folder_zero_fill or 4)
    prefix = downloader.safe_name(title) + " "
    # 예전 파일 번호 -> 새 번호. old_map({순번: 예전 번호})이 없으면 예전 번호 = 사이트 순번(1.18.4 이하)
    mapping = {}
    for ep in episodes:
        if ep.get("order") is None:
            continue
        old_no = (old_map or {}).get(ep["order"], ep["order"]) if old_map is not None else ep["order"]
        mapping[old_no] = ep["no"]
    moves = []
    for f in os.listdir(series_dir):
        if not f.startswith(prefix) or not f.lower().endswith(".zip"):
            continue
        rest = f[len(prefix):]
        m = kavita_yaml._EP_NO_RE.match(rest)
        if not m:
            continue
        old_no = int(m.group(1))
        new_no = mapping.get(old_no)
        if new_no is None or new_no == old_no:
            continue
        new_name = prefix + str(new_no).zfill(zf) + rest[m.end(1):]
        moves.append((f, new_name))
    if not moves:
        return 0
    downloader.wait_moves(series_dir)     # 옮기는 중인 zip이 다 들어간 뒤에 이름 변경
    downloader.invalidate_dir(series_dir)
    try:
        for f, _new in moves:
            os.replace(os.path.join(series_dir, f), os.path.join(series_dir, f + ".renum"))
        for f, new in moves:
            dst = os.path.join(series_dir, new)
            src = os.path.join(series_dir, f + ".renum")
            if os.path.exists(dst):
                log("%s: 번호 변경 대상이 이미 있어 예전 파일 유지 - %s" % (title, f))
                os.replace(src, os.path.join(series_dir, f))
                continue
            os.replace(src, dst)
        log("%s: 회차 파일 %d개를 회차 제목 번호로 이름 변경 (예: %s -> %s)" %
            (title, len(moves), moves[0][0], moves[0][1]))
    except OSError as e:
        log("%s: 회차 번호 이름 변경 중 오류(일부만 적용됐을 수 있음) - %s" % (title, e))
    downloader.invalidate_dir(series_dir)
    return len(moves)


def adult_block_reason(cfg, t):
    """이 작품을 성인 인증 문제로 건너뛰어야 하면 사유 문자열, 아니면 None."""
    if not t.get("adult"):
        return None
    cookie = (cfg.get("KAKAO_COOKIE") or "").strip()
    if not cookie:
        return "성인 작품 - 성인 인증된 카카오 계정의 로그인 쿠키가 없어 받을 수 없음"
    if kakao_api._cookie_hash(cookie) in _adult_hashes(t):
        return "성인 인증 실패(현재 쿠키) - 쿠키를 바꾸면 다시 시도"
    return None


def adult_block_reason_any(cfg, t):
    """모든 계정이 막혔을 때만 사유 (한 계정이라도 시도할 수 있으면 None)"""
    reason = adult_block_reason(cfg, t)
    if reason and any(not adult_block_reason(account_cfg(cfg, c), t) for _n, c in extra_accounts(cfg)):
        return None
    return reason


SPECIALS_FILE = "특별회차_목록.txt"


def _ep_label(no):
    if no >= kakao_api.SPECIAL_EP_BASE:
        return "특별회차(사이트 %d번째 회차, 파일 %d화)" % (no - kakao_api.SPECIAL_EP_BASE, no)
    return "%d화" % no


def _record_special(series_dir, title, no, subtitle):
    """9000번대로 저장한 특별 회차가 무엇인지 시리즈 폴더의 안내 파일에 남긴다."""
    path = os.path.join(series_dir, SPECIALS_FILE)
    try:
        lines = []
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                lines = [l.rstrip("\n") for l in f if l.strip()]
        header = [
            "# %s - 9000번대 회차 안내" % title,
            "# 카카오페이지 회차 제목에 'N화' 번호가 없는 회차(프롤로그/외전/후기/특별편 등)와",
            "# 앞 회차와 번호가 겹치는 회차(시즌2에서 1화부터 다시 시작 등)는 본편과 섞이지 않게",
            "# '9000 + 사이트 순번'으로 저장합니다. 아래는 파일 번호 = 실제 회차 제목입니다.",
        ]
        body = [l for l in lines if not l.startswith("#")]
        entry = "%04d화 = %s" % (no, subtitle or "(제목 없음)")
        if not any(l.startswith("%04d화 " % no) for l in body):
            body.append(entry)
        body.sort()
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(header + body) + "\n")
    except OSError:
        pass


def novel_file_name(title, no, folder_zero_fill=4):
    return "%s %s화.epub" % (downloader.safe_name(title), str(no).zfill(int(folder_zero_fill or 4)))


def _download_novel_episode(cfg, session, root, title, sid, ep, t, force=False, log=print):
    """웹소설 회차 하나를 EPUB으로 저장. 반환은 download_episode와 같은 모양
    (ok, skipped, 단어수, err). 볼 수 없는 회차 예외는 그대로 올린다."""
    from . import novel_epub
    no = ep["no"]
    fz = _num(cfg, "FOLDER_ZERO_FILL", 4)
    series_dir = downloader.title_dir(root, title, sid)
    path = os.path.join(series_dir, novel_file_name(title, no, fz))
    if os.path.exists(path) and not force:
        return True, True, 0, None
    data = kakao_api.fetch_novel_episode(session, sid, ep["product_id"], log=log)
    cover = None
    cover_src = t.get("cover_url") or t.get("thumbnail")
    if not data["images"] and cover_src:
        got = downloader.fetch_cover_bytes(session, cover_src, log=log)
        if got:
            mt = {".png": "image/png", ".gif": "image/gif", ".webp": "image/webp"}.get(got[1], "image/jpeg")
            cover = (got[0], mt)
    ep_title = ep.get("subtitle") or ("%s %d화" % (title, no))
    # 웹툰 zip처럼 임시 작업 경로(_outbox)에서 만든 뒤 라이브러리로 옮긴다 - 라이브러리가 원격 마운트여도
    # 만드는 도중의 파일이 보이지 않고, 마운트에는 다 만든 파일을 한 번에 쓴다 (옮기며 드라이브 변경 감시에도 알림)
    box = os.path.join(kakao_temp_root(cfg), "_outbox", str(sid))
    os.makedirs(box, exist_ok=True)
    local = os.path.join(box, os.path.basename(path))
    novel_epub.build_epub(
        local, ep_title, title, t.get("author") or "", data["sections"], data["images"],
        css=data["css"], cover=cover, identifier="kakaopage:%s:%s" % (sid, ep["product_id"]),
        episode_no=no)
    path = downloader._queue_move(local, series_dir, os.path.basename(path), log=log, wait=True)
    kavita_yaml.remember_epub_words(path, data["words"])
    time.sleep(max(0.0, float(_num(cfg, "DELAY_SECONDS", 1.0))))
    return True, False, data["words"], None


def platform_label(t, with_kind=False):
    base = "카카오웹소설" if _is_novel(t) else "카카오웹툰"
    if with_kind:
        from . import pipeline as _pl
        kind = _pl.kind_label(t, "kakao")
        if kind:
            return "[%s·%s]" % (base, kind)
    return "[%s]" % base


def _is_novel(t):
    return "소설" in str((t or {}).get("category") or "")


def _migrate_title_folder(root, old_title, new_title, sid, log=print):
    """제목이 바뀌면(예: 1.16.0에서 깨진 제목으로 저장된 경우) 기존 시리즈 폴더와
    그 안의 회차 파일 이름을 새 제목으로 옮긴다. 새 폴더가 이미 있으면 파일만
    새 폴더로 옮긴다."""
    if not old_title or old_title == new_title:
        return
    old_dir = downloader.title_dir(root, old_title, sid)
    new_dir = downloader.title_dir(root, new_title, sid)
    if not os.path.isdir(old_dir) or os.path.abspath(old_dir) == os.path.abspath(new_dir):
        return
    downloader.wait_moves(old_dir)
    try:
        os.makedirs(new_dir, exist_ok=True)
        old_prefix = downloader.safe_name(old_title) + " "
        new_prefix = downloader.safe_name(new_title) + " "
        for f in os.listdir(old_dir):
            nf = new_prefix + f[len(old_prefix):] if f.startswith(old_prefix) else f
            src, dst = os.path.join(old_dir, f), os.path.join(new_dir, nf)
            if os.path.exists(dst):
                continue
            os.replace(src, dst)
        try:
            os.rmdir(old_dir)
        except OSError:
            pass
        log("카카오 %s: 제목 변경에 맞춰 폴더/파일 이름 정리 (%s -> %s)" % (sid, old_title, new_title))
    except OSError as e:
        log("카카오 %s: 폴더 이름 정리 실패(무시) - %s" % (sid, e))
    downloader.invalidate_dir(old_dir)
    downloader.invalidate_dir(new_dir)


def _refresh_info(cfg, session, sid, t, log=print):
    info = kakao_api.fetch_series_info(session, sid)
    if not info:
        return t
    patch = _info_patch(info)
    if patch.get("title") and patch["title"] != t.get("title"):
        _migrate_title_folder(series_root(cfg, t), t.get("title"), patch["title"], sid, log=log)
    ss.upsert_kakao_title({sid: patch})
    t = dict(t)
    t.update(patch)
    return t


_repair_started = False


def repair_old_records_async(cfg):
    """예전 버전(INFO_VERSION 미만)으로 저장된 작품 정보를 백그라운드에서 한 번 고친다
    (대시보드 폴링에서 호출, 프로세스당 1회)."""
    global _repair_started
    if _repair_started:
        return
    bad = [sid for sid, t in ss.load_kakao_titles().items()
           if int(t.get("info_version") or 0) < INFO_VERSION]
    _repair_started = True
    if not bad:
        return

    def _run():
        session = build_session_from_cfg(cfg)
        for sid in bad:
            t = ss.get_kakao_title(sid)
            if t:
                _refresh_info(cfg, session, sid, t, log=ss.append_log)
                time.sleep(0.3)

    import threading
    threading.Thread(target=_low_prio(_run), name="webtoon_manager_kakao_repair", daemon=True).start()


# ---------------------------------------------------------------------------
# 연재 목록 스캔 (네이버 요일별/완결 스캔과 같은 역할)
# ---------------------------------------------------------------------------
# 목록 항목에 표지 정보가 없는 작품은 작품 정보 API로 표지를 채우는데, 한 번의
# 스캔에서 너무 많이 요청하지 않도록 상한을 둔다(나머지는 다음 스캔 때 채움).
THUMB_FILL_PER_SCAN = 60


def _merge_scan_result(cfg, merged, log=print, finished_scan=False):
    """스캔으로 모은 {sid: rec}를 kakao_titles.json에 반영한다. 사용자가 고른
    구독/구독해제/제외는 그대로 두고, 새로 발견한 작품은 네이버와 같은 규칙
    (작가 자동구독 / 신간 자동구독 설정)으로 판단한다."""
    from . import pipeline
    old = ss.load_kakao_titles()
    at = ss.load_authors_tags()
    author_names = set(a.strip() for a in at.get("authors", []) if a.strip())
    auto_new = bool(cfg.get("AUTO_SUBSCRIBE_NEW_TITLES")) and bool(old)
    if finished_scan:
        # 네이버 완결 스캔과 동일: 완결작은 작가/신간 자동구독 대상에서 뺀다
        author_names, auto_new = set(), False

    patch = {}
    for sid, rec in merged.items():
        o = old.get(sid, {})
        p = pipeline._autosubscribe_patch(rec, o, author_names, auto_new=auto_new)
        if o.get("thumbnail"):
            # 작품 정보 API로 받아둔 정식 표지를 목록의 카드 이미지로 덮어쓰지 않는다
            # (표지가 바뀌면 kavita.yaml cover도 매번 바뀌어 파일이 계속 다시 써짐)
            p["thumbnail"] = o["thumbnail"]
        if finished_scan and o.get("weekdays"):
            p["weekdays"] = o["weekdays"]   # 완결 스캔은 요일 정보를 지우지 않음
        if not o and not p.get("subscribed"):
            p.setdefault("last_downloaded_no", None)
        patch[sid] = p
    pipeline.apply_bl_policy(cfg, patch, old, log=log, label="카카오: ")
    ss.upsert_kakao_title(patch)
    return patch


def _apply_waitfree_autosubscribe(cfg, patch, log=print):
    """'기다무 자동 구독'이 켜져 있으면 연재 중인 기다무 작품을 구독으로 올린다.
    네이버 '매일+ 자동 구독'과 같은 규칙: 사용자가 구독/구독해제/제외를 한 번도
    고르지 않은(전부 기본값인) 작품만 건드린다. 완결작은 대상이 아니다."""
    from . import pipeline as _plx
    toon_on = _plx._truthy(cfg.get("KAKAO_DOWNLOAD_WAITFREE"))
    novel_on = _plx._truthy(cfg.get("KAKAO_NOVEL_DOWNLOAD_WAITFREE")) and novel_enabled(cfg)
    current = ss.load_kakao_titles()
    # '기다무 작품 다운로드'가 꺼진 쪽(웹툰/웹소설)은 예전에 자동 구독됐던 기다무 작품을
    # 구독 전 상태로 되돌린다(직접 구독한 작품은 그대로). 다시 켜면 다음 스캔 때 다시 자동 구독.
    off = {sid: {"subscribed": False, "auto_subscribed": None}
           for sid, t in current.items()
           if t.get("auto_subscribed") == "waitfree" and t.get("subscribed") and not t.get("manual_subscribed")
           and not (novel_on if _is_novel(t) else toon_on)}
    if off:
        ss.upsert_kakao_title(off)
        log("기다무 작품 받기가 꺼져 있어 자동 구독됐던 기다무 작품 %d개를 구독 전 상태로 되돌림" % len(off))
        current = ss.load_kakao_titles()
    if not (toon_on or novel_on):
        return 0
    promote = {}
    # 예전 버전이 쿠키 없이 자동 구독해 둔 성인 기다무 작품은 받을 수 없으므로
    # 자동 구독 이전 상태로 되돌린다(사용자가 직접 구독한 작품은 건드리지 않음)
    from . import pipeline as _pl
    demote = {sid: {"subscribed": False, "auto_subscribed": None}
              for sid, t in current.items()
              if t.get("auto_subscribed") and t.get("subscribed")
              and (adult_block_reason(cfg, t) or _pl.bl_blocked(cfg, t))}
    if demote:
        ss.upsert_kakao_title(demote)
        log("카카오 자동 구독 작품 중 %d개(성인 인증 쿠키 없음 / BL·GL 장르 비허용)를 자동 구독에서 뺐습니다" % len(demote))
        current = ss.load_kakao_titles()
    for sid in patch:
        t = current.get(sid) or {}
        if not t.get("waitfree") or t.get("status") == "완결":
            continue
        if not (novel_on if _is_novel(t) else toon_on):
            continue
        if adult_block_reason(cfg, t):
            continue   # 성인 인증 쿠키가 없으면 받을 수 없으니 자동 구독하지 않음
        if _pl.bl_blocked(cfg, t):
            continue   # BL 장르 다운로드를 허용하지 않으면 자동 구독하지 않음
        if t.get("subscribed") or t.get("excluded") or t.get("unsubscribed"):
            continue
        promote[sid] = {"subscribed": True, "auto_subscribed": "waitfree"}
    if promote:
        ss.upsert_kakao_title(promote)
        log("카카오 기다무 자동 구독: %d개 작품을 새로 구독 처리함" % len(promote))
    return len(promote)


def _needs_check(cfg, t, now=None):
    """자동 사이클에서 이 작품의 회차 목록을 다시 볼 필요가 있는지.
    - 새 회차가 올라왔거나(last_slide_added_dt 변경) 아직 한 번도 안 봤으면 확인
    - 기다무 사용이 켜져 있고, 볼 수 없는 회차가 남아 있고, 대여권 충전 시간이
      지났으면 확인
    그 외에는 건너뛴다(구독작이 수백~천 개일 때 매 주기 전체 조회를 피하기 위함)."""
    now = now or time.time()
    if not t.get("checked_slide_dt") or t.get("checked_slide_dt") != t.get("last_slide_added_dt"):
        return True
    if not t.get("last_slide_added_dt"):
        return True
    if (cfg.get("KAKAO_USE_OWNED_TICKETS") and t.get("has_locked")
            and now - float(t.get("last_checked_at") or 0) >= 24 * 3600):
        return True   # 보유 대여권이 새로 생겼을 수 있으니 하루 1번은 확인
    if (cfg.get("KAKAO_USE_OWNED_TICKETS") and t.get("has_locked")
            and float(t.get("gift_at") or 0) > float(t.get("last_checked_at") or 0)):
        return True   # 오늘의 선물로 대여권을 받았으면 바로 사용
    # 기다무 대여권은 여기서 보지 않는다 - 5분마다 도는 기다무 확인(run_waitfree_tick)이 충전된 작품만 받는다
    return False


WAITFREE_TICK_MAX = 30   # 기다무 확인 한 번에 처리할 작품 수 (최소 - 동시 처리 수 x 10까지 늘림, tick_max)


def waitfree_period(t):
    """기다무 충전 주기(초). 작품 정보의 waitfree_period_by_minute (3시간 기다무면 180분), 없으면 24시간."""
    return max(60, int(t.get("waitfree_period_min") or 1440)) * 60


def waitfree_label(t):
    """'3시간 기다무', '1일 기다무' (다운로드 이력에 어느 기다무로 열었는지 표시)"""
    m = max(1, int(t.get("waitfree_period_min") or 1440))
    n = ("%d일" % (m // 1440)) if m % 1440 == 0 else (("%d시간" % (m // 60)) if m % 60 == 0 else "%d분" % m)
    return n + " 기다무"


PLAN_AM_MIN_PERIOD = 1440 * 60   # 확인 계획에서 오전에만 쓰는 기다무: 충전 주기 1일 이상 (1일·2일·3일·7일)


# 카카오는 최신 10화(무료 회차 포함)는 기다무 대여권으로 열 수 없다. 잠긴 회차가 그것뿐이면 대여권이 충전돼도
# 쓸 데가 없으므로, 그런 작품은 기다무 주기(3시간 등)마다 보지 않고 하루 한 번만 다시 본다(waitfree_idle_until).
# 그 사이 새 회차가 올라와 열 수 있는 회차가 생기면 전체 실행(연재 요일)이 쓰고 이 표시를 지운다.
WAITFREE_LATEST_EXCLUDED = 10
WAITFREE_IDLE_SEC = 24 * 3600

# 충전 시각 '정각'에 쓰면 카카오 쪽 시계·처리 차이로 아직 충전 전이라고 거절되는 일이 있어, 충전 1분 뒤부터 쓴다
WAITFREE_READY_GRACE = 60


def _plan_am(cfg, t):
    from . import pipeline as _pl
    return _pl.plan_enabled(cfg) and waitfree_period(t) >= PLAN_AM_MIN_PERIOD


def _am_ready(c):
    """충전 시각 c → 쓸 시각: 오전(05~12시) 안이면 그대로, 05시 전이면 그날 05시, 12시 이후면 다음 날 05시"""
    from .pipeline import PLAN_AM
    lt = time.localtime(c)
    if PLAN_AM[0] <= lt.tm_hour < PLAN_AM[1]:
        return c
    day = 0 if lt.tm_hour < PLAN_AM[0] else 1
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + day, PLAN_AM[0], 0, 0, 0, 0, -1))


def plan_open_left(t):
    """기다무 대여권으로 열 수 있는 남은 회차 (전체 - 받은 마지막 - 최신 10화), 전체 회차를 모르면 None"""
    if not t.get("episode_count"):
        return None
    return int(t["episode_count"]) - int(t.get("last_downloaded_no") or 0) - WAITFREE_LATEST_EXCLUDED


def ready_at(cfg, t, account, now=None):
    """이 계정이 이 작품에서 기다무 대여권을 쓸 수 있는 시각: 충전 시각(쓴 시각 + 주기 + 1분). 이 작품에서 쓴 적이 없으면 지금.
    신규 회차 확인 계획을 켰으면 1일 이상 기다무는 오전(05~12시)에만 - 그 밖에 충전되면 다음 오전으로."""
    used = _ticket_at(t, account)
    at = used + waitfree_period(t) + WAITFREE_READY_GRACE if used else (now or time.time())
    return _am_ready(at) if _plan_am(cfg, t) else at


def waitfree_late(t, account, now=None, cfg=None):
    """이 계정의 기다무 대여권을 쓸 수 있게 된 시각(충전, 새벽 시간대로 미뤘으면 그 시작)보다 몇 초 늦게 쓰는지.
    이 작품에서 처음 쓰면(예정 시각 모름) None"""
    if not _ticket_at(t, account):
        return None
    return max(0, int((now or time.time()) - ready_at(cfg or {}, t, account)))


def late_text(sec):
    """지연 시간 표시: '바로', '12분', '2시간 5분', '3일 4시간'"""
    m = int(sec or 0) // 60
    if m < 1:
        return "바로"
    if m < 60:
        return "%d분" % m
    if m < 1440:
        return "%d시간%s" % (m // 60, " %d분" % (m % 60) if m % 60 else "")
    return "%d일%s" % (m // 1440, " %d시간" % (m % 1440 // 60) if m % 1440 >= 60 else "")


def _waitfree_candidates(cfg):
    """기다무 확인 대상 ([계정 번호], {sid: 작품}) - 충전 여부는 보지 않음.
    구독 중이거나 구매 작품이고, 대여권으로 열 회차가 남아 있는(has_locked) 기다무 작품만. 완결작도 포함."""
    if not (cfg.get("KAKAO_ENABLE") and cfg.get("KAKAO_USE_WAITFREE")):
        return [], {}
    job = ss.load_job_state()
    # 쿠키 만료·로그인 안 됨으로 확인된 추가 계정은 빼고 센다 (그 계정 때문에 5분마다 다시 돌지 않게).
    # 다음 전체 실행에서 그 계정이 다시 로그인되면 표시가 풀린다.
    nums = [n for n, _c in accounts(cfg) if n == 1 or not job.get("kakao_cookie_expired_notified_%d" % n)]
    if not nums:
        return [], {}
    from . import pipeline as _pl
    out = {}
    now = time.time()
    for sid, t in ss.load_kakao_titles().items():
        if not (t.get("waitfree") and t.get("has_locked")) or t.get("excluded") or t.get("unsubscribed"):
            continue
        if float(t.get("waitfree_idle_until") or 0) > now:
            continue   # 남은 잠긴 회차가 최신 10화뿐(대여권으로 못 엶) - 하루 뒤 다시
        if not (t.get("subscribed") or t.get("purchased")) or (_is_novel(t) and not novel_enabled(cfg)):
            continue
        if adult_block_reason_any(cfg, t) or _pl.bl_blocked(cfg, t):
            continue
        if _pl.plan_enabled(cfg):
            left = plan_open_left(t)
            if left is not None and left <= 0:
                continue   # 확인 계획: 남은 회차가 10개 이하(최신 10화) - 대여권 대신 연재일 오후에 새 회차만
        out[sid] = t
    return nums, out


def waitfree_due_titles(cfg, now=None):
    """기다무 대여권이 (어느 계정이든) 충전돼 지금 쓸 수 있는 작품 {sid: 작품}. 충전 전인 작품은 빠진다."""
    nums, cands = _waitfree_candidates(cfg)
    now = now or time.time()
    from . import daily_plan
    cands = daily_plan.allowed(cfg, cands, now)   # 하루 계획표를 켰으면 오늘 계획에 든 작품만
    return {sid: t for sid, t in cands.items() if any(ready_at(cfg, t, n, now) <= now for n in nums)}


def next_charge_at(cfg, now=None):
    """지금 이후 가장 먼저 충전되는 기다무 대여권 시각 (없으면 None) - 기다무 확인을 그 시각에 맞춰 깨우려고"""
    nums, cands = _waitfree_candidates(cfg)
    now = now or time.time()
    from . import daily_plan
    cands = daily_plan.allowed(cfg, cands, now)
    best = None
    for t in cands.values():
        for n in nums:
            at = ready_at(cfg, t, n, now)
            if at > now and (best is None or at < best):
                best = at
    return best


SPREAD_PERIODS = (1440, 2880, 4320, 10080)   # 시간대에 고르게 펴는 기다무: 1일·2일·3일·7일 (분)


def _at_hour(ts, hour, day_offset=0):
    lt = time.localtime(ts)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + day_offset, hour, 0, 0, 0, 0, -1))


def spread_plan(cfg, titles, start_h, end_h, now=None):
    """1일·2일·3일 기다무 중 대여권을 실제로 쓰는 작품(구독·구매 + 잠긴 회차 남음)의 다음 충전을 start_h~end_h
    (끝 미포함)에 같은 간격으로 다시 놓는 계획. 반환 {sid: (patch, 지금 충전 시각, 옮길 시각)}.
    - 시간대 안에서의 순서는 지금 그대로, 날짜(2일·3일 기다무는 며칠 뒤)도 그대로 두고 시각만 바꾼다
    - 실제 충전보다 앞당기지 않는다(카카오가 거절) - 자리가 충전보다 이르면 충전 시각 그대로
    - 한 작품의 계정들은 같은 시각으로(한 번 열 때 같이 씀), 가장 늦게 충전되는 계정 기준
    대여권은 '쓴 시각 + 주기'에 다시 충전되므로 마지막 사용 시각을 (옮길 시각 - 주기)로 바꿔 둔다."""
    now = now or time.time()
    nums, cands = _waitfree_candidates(cfg)
    if not nums:
        return {}
    span = ((end_h - start_h) % 24 or 24) * 3600

    def window(cur):
        """cur 이후 처음 쓸 수 있는 시간대의 시작 (cur가 시간대 안이면 그날 시간대의 시작)"""
        w = _at_hour(cur, start_h)
        if w > cur:
            w = _at_hour(cur, start_h, -1)
        if cur - w < span:
            return w
        nxt = _at_hour(cur, start_h)
        return nxt if nxt > cur else _at_hour(cur, start_h, 1)

    items = []
    for sid, t0 in cands.items():
        t = titles.get(sid) or t0
        pm = int(t.get("waitfree_period_min") or 1440)
        if pm not in SPREAD_PERIODS:
            continue
        period = pm * 60
        cur = max(now, max((_ticket_at(t, n) + period) if _ticket_at(t, n) else now for n in nums))
        w = window(cur)
        items.append((max(0.0, cur - w), w, cur, sid, period, t))
    items.sort(key=lambda x: (x[0], x[3]))
    plan = {}
    for i, (_pos, w, cur, sid, period, t) in enumerate(items):
        slot = max(w + span * (i + 0.5) / len(items), cur)
        stamp = slot - period
        patch = {"last_ticket_at": stamp}
        if any(n != 1 for n in nums):
            patch["ticket_at_acc"] = dict(t.get("ticket_at_acc") or {}, **{str(n): stamp for n in nums if n != 1})
        plan[sid] = (patch, cur, slot)
    return plan


def spread_short_plan(cfg, titles, now=None):
    """1시간·2시간·3시간·12시간처럼 하루보다 짧은 기다무는 시간대에 몰 수 없으므로(주기마다 다시 충전), 주기별로 묶어
    한 주기 안에 같은 간격으로 퍼뜨린다 - 예: 3시간 기다무 240개면 45초마다 하나씩 충전되게(한꺼번에 몰리지 않게).
    순서는 지금 그대로, 앞당기지 않고(카카오가 거절), 한 작품의 계정들은 같은 시각으로. 반환은 spread_plan과 같다."""
    now = now or time.time()
    nums, cands = _waitfree_candidates(cfg)
    if not nums:
        return {}
    groups = {}
    for sid, t0 in cands.items():
        t = titles.get(sid) or t0
        pm = int(t.get("waitfree_period_min") or 1440)
        if pm >= 1440:
            continue
        period = pm * 60
        cur = max(now, max((_ticket_at(t, n) + period) if _ticket_at(t, n) else now for n in nums))
        groups.setdefault(period, []).append((cur, sid, t))
    plan = {}
    for period, items in groups.items():
        # 주기를 원으로 보고(충전 시각 = 지금 기준 0~주기), 가장 넓게 빈 곳 다음부터 한 바퀴 돌며 앞 작품과
        # 최소 (주기 / 작품 수)만큼 떨어지게 민다. 몰려 있는 것만 조금씩 늦어지고(최대 한 주기 미만), 고른 것은 그대로.
        items.sort(key=lambda x: (x[0], x[1]))
        n_items = len(items)
        gap = period / n_items
        xs = [cur - now for cur, _sid, _t in items]
        gaps = [(xs[(j + 1) % n_items] + (period if j == n_items - 1 else 0)) - xs[j] for j in range(n_items)]
        start = (max(range(n_items), key=lambda j: gaps[j]) + 1) % n_items
        prev = None
        for k in range(n_items):
            j = (start + k) % n_items
            cur, sid, t = items[j]
            u = xs[j] + (period if j < start else 0)
            new_u = u if prev is None else max(u, prev + gap)
            prev = new_u
            slot = cur + (new_u - u)
            stamp = slot - period
            patch = {"last_ticket_at": stamp}
            if any(n != 1 for n in nums):
                patch["ticket_at_acc"] = dict(t.get("ticket_at_acc") or {}, **{str(n): stamp for n in nums if n != 1})
            plan[sid] = (patch, cur, slot)
    return plan


def spread_waitfree(cfg, log=print, now=None):
    """신규 회차 확인 계획을 켰으면 매일 목록 수집(완결 스캔) 때 부른다: 1일 이상 기다무의 충전 시각을 오전(05~12시)에 고르게.
    반환: 옮긴 작품 수 (꺼져 있으면 None)"""
    from . import pipeline as _pl0
    if not _pl0.plan_enabled(cfg) or not (cfg.get("KAKAO_ENABLE") and cfg.get("KAKAO_USE_WAITFREE")):
        return None
    start_h, end_h = _pl0.PLAN_AM   # 확인 계획: 1일 이상 기다무는 오전에
    now = now or time.time()
    titles = ss.load_kakao_titles()
    plan = spread_plan(cfg, titles, start_h, end_h, now)
    short = spread_short_plan(cfg, titles, now)   # 1·2·3·12시간 기다무는 주기 안에서 고르게
    long_n = len(plan)
    plan.update(short)
    nums = [n for n, _c in accounts(cfg)] or [1]
    patches, moved = {}, 0
    with _busy_lock:
        busy = set(_busy)
    for sid, (patch, cur, slot) in plan.items():
        if sid in busy or abs(slot - cur) < 60:
            continue    # 지금 받는 중인 작품(대여권 시각이 바뀌는 중)과 거의 그대로인 것은 건드리지 않음
        cur_t = ss.get_kakao_title(sid) or {}
        if any(_ticket_at(cur_t, n) != _ticket_at(titles.get(sid) or {}, n) for n in nums):
            continue    # 계획을 세우는 사이에 대여권을 썼음
        patches[sid] = patch
        moved += 1
    if patches:
        ss.upsert_kakao_title(patches)
        ss.flush_titles()
        ss.save_job_state({"waitfree_plan": {}})   # 하루 계획표: 충전 시각이 바뀌었으니 다음 확인 때 오늘 계획을 다시 짠다
    hours = max(1, (end_h - start_h) % 24 or 24)
    log("카카오 기다무: 1·2·3일 기다무 %d개를 %02d~%02d시에 고르게(시간당 약 %d개), 하루보다 짧은 기다무 %d개는 "
        "주기 안에서 고르게 - 옮김 %d개" % (long_n, start_h, (end_h - 1) % 24, round(long_n / hours), len(short), moved))
    ss.save_job_state({"waitfree_spread_at": now})
    return moved


def tick_max(cfg):
    """기다무 확인 한 번에 처리할 작품 수: 동시 처리 수 x 10 (최소 WAITFREE_TICK_MAX) - 동시 수를 늘리면 한 번에 더 많이"""
    return max(WAITFREE_TICK_MAX, 10 * max(1, min(10, _num(cfg, "PARALLEL_TITLES", 2))))


def order_key(known, period, now):
    """기다무 순서 키: 충전 시각을 아는 것 먼저, 그중 '주기 몇 번만큼 늦었나'(늦은 시간 / 충전 주기)가 큰 것부터.
    같은 시간을 늦어도 짧은 기다무가 잃는 대여권이 더 많다 (3시간 기다무가 12시간 밀리면 4장, 1일 기다무는 0.5장) -
    예전처럼 충전 시각이 오래된 순서면 3시간 기다무가 수많은 1일 기다무 뒤에서 하루 넘게 기다렸다."""
    if not known:
        return (1, 0.0)
    return (0, -max(0.0, now - min(known)) / max(60, period or 86400))


def waitfree_order(cfg, due, now=None):
    """기다무 확인 순서 [(sid, 작품)]: '주기 몇 번만큼 늦었나'가 큰 것부터 (order_key).
    이 작품에서 아직 대여권을 쓴 적이 없어 충전 시각을 모르는 작품은 그 뒤에 - 예전엔 이런 작품(수백 개)이
    '아주 오래전 충전'으로 계산돼 맨 앞에 서는 바람에 이미 쓰던 3시간 기다무가 그 뒤에서 몇 시간씩 기다렸다."""
    nums = [n for n, _c in accounts(cfg)] or [1]
    now = now or time.time()

    def key(kv):
        t = kv[1]
        return order_key([ready_at(cfg, t, n) for n in nums if _ticket_at(t, n)], waitfree_period(t), now)
    return sorted(due.items(), key=key)


# 기다무가 밀린 동안은 작품마다 kavita.yaml(표지 포함)을 다시 쓰지 않고 모아 뒀다가, 밀린 것이 빠지면 한 번에 쓴다
# (yaml 쓰기·표지가 작품 처리 시간의 1/3쯤 - 그동안 대여권 충전 시각이 계속 늦어졌다). 재시작해도 남게 파일로.
_YAML_PENDING_LOCK = threading.Lock()


def _yaml_pending_path():
    return os.path.join(ss.DATA_DIR, "kakao_yaml_pending.json")


def yaml_pending():
    try:
        with open(_yaml_pending_path(), encoding="utf-8") as f:
            return [str(x) for x in json.load(f) or []]
    except (OSError, ValueError):
        return []


def _yaml_pending_add(sid):
    with _YAML_PENDING_LOCK:
        cur = yaml_pending()
        if str(sid) not in cur:
            ss.write_json(_yaml_pending_path(), cur + [str(sid)])


def flush_pending_yaml(cfg, log=print, limit=None, cancel_check=None):
    """미뤄 둔 kavita.yaml을 쓴다 -> 쓴 수"""
    todo = yaml_pending()
    if not todo:
        return 0
    session = build_session_from_cfg(cfg)
    done = []
    for sid in todo[:limit] if limit else todo:
        if cancel_check and cancel_check():
            break
        try:
            update_yaml(cfg, sid, session, log=log)
        except Exception as e:  # noqa: BLE001 - 하나가 실패해도 나머지는
            log("kavita.yaml 갱신 실패(%s): %s" % (sid, e))
        done.append(sid)
    with _YAML_PENDING_LOCK:
        ss.write_json(_yaml_pending_path(), [s for s in yaml_pending() if s not in set(done)])
    if done:
        log("카카오 기다무: 미뤄 둔 kavita.yaml %d개 갱신" % len(done))
    return len(done)


def flush_leftovers(cfg, log=print):
    """재시작 등으로 옮기다 만 zip(임시 폴더 _outbox)을 라이브러리로 옮긴다 - 전체 실행(몇 시간마다)까지 기다리지 않게.
    이 프로세스에서 옮기는 중인 게 있으면 그쪽이 마저 옮기므로 건드리지 않는다. 반환: 옮긴 수"""
    if not cfg.get("KAKAO_ENABLE") or downloader.moves_pending():
        return 0
    if not os.path.isdir(os.path.join(kakao_temp_root(cfg), "_outbox")):
        return 0
    try:
        return downloader.flush_outbox(kakao_temp_root(cfg), log=log)
    except Exception as e:  # noqa: BLE001
        log("카카오: 남은 zip 정리 실패(무시): %s" % e)
        return 0


def _rotate_unused(sid, t, before, log=print):
    """기다무 확인에서 충전된 것으로 본 계정이 이번에 대여권을 쓰지도, 기록이 바뀌지도 않았으면(회차 목록 조회 실패,
    받기 실패, 대여권 사용 전에 끝남 등) 최대 1시간 뒤 다시 보도록 기록한다. 그러지 않으면 이 작품은 계속 '가장 오래 밀린
    작품'으로 남아 확인할 때마다 맨 앞 30개를 차지하고, 그 뒤의 작품(수백~천 개)은 차례가 오지 않는다."""
    if not before:
        return
    cur = ss.get_kakao_title(sid) or {}
    if float(cur.get("waitfree_idle_until") or 0) > time.time() or not cur.get("has_locked"):
        return   # 하루 뒤로 미뤄졌거나 열 회차가 없어 기다무 확인에서 빠짐
    stuck = [n for n, old in before.items() if _ticket_at(cur, n) == old]
    if not stuck:
        return
    stamp = _waitfree_backoff(cur)
    patch = {}
    acc = dict(cur.get("ticket_at_acc") or {})
    for n in stuck:
        if n == 1:
            patch["last_ticket_at"] = stamp
        else:
            acc[str(n)] = stamp
    if any(n != 1 for n in stuck):
        patch["ticket_at_acc"] = acc
    ss.upsert_kakao_title({sid: patch})
    log("%s: 충전된 것으로 본 기다무 대여권(계정 %s)을 이번에 쓰지 못함 - %d분 뒤 다시 확인 (결과: %s)" % (
        cur.get("title") or sid, ",".join(map(str, stuck)), min(waitfree_period(cur), 3600) // 60,
        (cur.get("last_result") or "")[:120]))


def run_waitfree_tick(cfg, log=print, show_status=True):
    """충전된 기다무 대여권만 바로 쓰는 가벼운 실행 (스케줄러가 몇 분마다 부름).
    자동 실행 주기(기본 4시간)를 기다리지 않으므로 3시간 기다무도 충전될 때마다 1화씩 받는다.
    전체 실행 등 다른 작업 중에도 불린다(작업 잠금 없이) - 같은 작품을 동시에 받는 건 download_series_all이 막는다."""
    flush_leftovers(cfg, log=log)
    _repair_has_locked_once(log=log)
    due = waitfree_due_titles(cfg)
    cap = tick_max(cfg)
    res = {"titles": len(due), "downloaded": 0, "waitfree_used": 0, "backlog": len(due) > cap}
    # 충전돼 기다리는 기다무 수 - 화면(wtm_status job)과 디스코드봇 채우기 운영이 본다 (밀린 동안 전체 실행을 따로 돌리지 않게)
    ss.save_job_state({"waitfree_due": len(due), "waitfree_backlog": res["backlog"], "waitfree_due_at": time.time()})
    if not due:
        flush_pending_yaml(cfg, log=log)   # 밀린 것이 다 빠졌으면 미뤄 둔 yaml을 쓴다
        return res
    # 한 번에 너무 많이 붙잡고 있으면 같은 스케줄러가 도는 네이버·전체 실행이 그동안 밀린다.
    # 순서(waitfree_order)대로 tick_max개(동시 처리 수 x 10)만 하고 나머지는 다음 확인 때.
    order = waitfree_order(cfg, due)
    if len(order) > cap:
        log("카카오 기다무: 대여권이 충전된 작품 %d개 중 %d개만 이번에 확인 (나머지는 다음 확인 때, kavita.yaml은 밀린 것이 빠진 뒤 한 번에)"
            % (len(order), cap))
        order = order[:cap]
    due = dict(order)
    log("카카오 기다무: 대여권이 충전된 작품 %d개 확인" % len(due))
    session = build_session_from_cfg(cfg)
    try:
        kakao_api.refresh_token(session, log=log)
    except kakao_api.KakaoAuthExpired as e:
        log("카카오페이지: %s" % e)
    dead, sessions = set(), []
    lock = threading.Lock()
    tls = threading.local()

    def _main_session():  # 작업 스레드마다 별도 세션 (requests.Session은 스레드 간 공유가 안전하지 않다)
        if getattr(tls, "main", None) is None:
            tls.main = session if threading.current_thread() is threading.main_thread() else build_session_from_cfg(cfg)
            tls.accounts = {}
        return tls.main

    def _session_for(n, cookie):  # 추가 계정 세션도 스레드마다 한 번 (로그인 확인 포함)
        _main_session()
        if n not in tls.accounts:
            tls.accounts[n] = account_session(cfg, n, cookie, log=log)
            with lock:
                sessions.append(tls.accounts[n])
        return tls.accounts[n]

    def _cancelled():
        return bool(res.get("encrypted")) or bool(ss.load_job_state().get("cancel_requested"))

    nums = [n for n, _c in accounts(cfg)] or [1]

    def _one(sid, t):
        if _cancelled():
            return
        if show_status:  # 전체 실행 중에 같이 돌 때는 그쪽 진행 표시를 덮어쓰지 않는다
            ss.save_job_state({"message": "기다무 대여권 사용: %s" % t.get("title", sid)})
        now = time.time()
        ready = [n for n in nums if ready_at(cfg, t, n, now) <= now]
        before = {n: _ticket_at(t, n) for n in ready}
        r = download_series_all(cfg, _main_session(), sid, log=log, dead=dead, session_for=_session_for,
                                cancel_check=_cancelled, defer_yaml=res["backlog"])
        with lock:
            res["downloaded"] += r.get("downloaded", 0)
            res["waitfree_used"] += r.get("waitfree_used", 0)
            if r.get("encrypted"):   # 나머지 작품도 받을 수 없다 - 대여권을 쓰지 않고 멈춘다
                res["encrypted"], res["backlog"] = True, False
        if not (r.get("cancelled") or r.get("busy") or r.get("auth_expired")):
            _rotate_unused(sid, t, before, log)

    # 작품 여러 개를 동시에 (설정 '동시 처리 작품 수', 카카오 전체 실행과 같은 값). 작품 하나가 회차 목록 조회·대여권·
    # 이미지 받기로 10~20초씩 걸려, 하나씩 하면 30개에 5~10분이 걸린다.
    workers = max(1, min(10, _num(cfg, "PARALLEL_TITLES", 2)))
    try:
        if workers == 1 or len(due) == 1:
            for sid, t in due.items():
                _one(sid, t)
        else:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="wtm_waitfree") as ex:
                futs = [ex.submit(_one, sid, t) for sid, t in due.items()]
                for f in as_completed(futs):
                    try:
                        f.result()
                    except Exception as e:  # noqa: BLE001
                        log("기다무 확인 중 오류(다음 작품은 계속): %s" % e)
    finally:
        kakao_api.save_session_cookies(session)
        for s in sessions:
            kakao_api.save_session_cookies(s)
    _notify_expired_accounts(cfg, dead, log=log)
    if not res["backlog"]:
        flush_pending_yaml(cfg, log=log, cancel_check=_cancelled)
    ss.flush_titles()   # 큰 작품 기록 파일은 30초마다만 쓰므로, 확인이 끝나면 바로 저장해 화면에 보이게
    kavita_yaml.flush_all()
    log("카카오 기다무: 대여권 %d장 사용 / 신규 %d화" % (res["waitfree_used"], res["downloaded"]))
    return res


def waitfree_schedule(cfg, t):
    """계정마다 다음 기다무 대여권 사용 가능 시각 [(계정 번호, 시각)]"""
    if not t.get("waitfree"):
        return []
    nums = [n for n, _c in accounts(cfg)]
    return [(n, ready_at(cfg, t, n)) for n in nums]


def next_waitfree_at(cfg, t):
    """이 작품에서 다음에 기다무 대여권을 쓸 수 있는 시각 (계정 중 가장 빠른 것). 계정이 없으면 None."""
    nums = [n for n, _c in accounts(cfg)]
    if not nums or not t.get("waitfree"):
        return None
    return min(ready_at(cfg, t, n) for n in nums)


def _fill_missing_thumbnails(session, log=print, limit=THUMB_FILL_PER_SCAN, should_cancel=None):
    titles = ss.load_kakao_titles()
    todo = [sid for sid, t in titles.items() if not t.get("thumbnail")][:limit]
    filled = 0
    for sid in todo:
        if should_cancel and should_cancel():
            break
        info = kakao_api.fetch_series_info(session, sid)
        if info.get("thumbnail"):
            ss.upsert_kakao_title({sid: {"thumbnail": info["thumbnail"],
                                         "cover_url": info.get("cover_url") or info["thumbnail"],
                                         "synopsis": info.get("synopsis") or ""}})
            filled += 1
        time.sleep(0.2)
    if filled:
        log("카카오페이지: 표지 %d개 채움" % filled)


def _scan_categories(cfg):
    cats = [(kakao_api.WEBTOON_CATEGORY_UID, "웹툰")]
    if novel_enabled(cfg):
        cats.append((kakao_api.NOVEL_CATEGORY_UID, "웹소설"))
    return cats


def run_kakao_scan_weekday(cfg, log=print, should_cancel=None):
    """월~일(tab 1~7) + 신작(tab 11) 목록을 모아 반영한다."""
    session = build_session_from_cfg(cfg)
    merged = {}
    cats = _scan_categories(cfg)
    for cat_uid, cat_label in cats:
      for tab, day in sorted(kakao_api.WEEKDAY_TABS.items()):
        if should_cancel and should_cancel():
            break
        ss.save_job_state({"message": "카카오페이지 %s %s요일 목록 수집 중" % (cat_label, "월화수목금토일"[tab - 1])})
        try:
            items = kakao_api.fetch_landing_all(session, tab_uid=tab, should_cancel=should_cancel,
                                                category_uid=cat_uid)
        except Exception as e:  # noqa: BLE001
            log("카카오페이지 %s %s 목록 수집 실패: %s" % (cat_label, day, e))
            continue
        for it in items:
            sid = str(it.get("series_id"))
            rec = merged.get(sid)
            if rec is None:
                rec = kakao_api.landing_item_to_title(it)
                rec["weekdays"] = []
                rec["new"] = False
                merged[sid] = rec
            if day not in rec["weekdays"]:
                rec["weekdays"].append(day)
    for cat_uid, cat_label in cats:
      if not (should_cancel and should_cancel()):
        ss.save_job_state({"message": "카카오페이지 %s 신작 목록 수집 중" % cat_label})
        try:
            for it in kakao_api.fetch_landing_all(session, tab_uid=kakao_api.TAB_NEW,
                                                  should_cancel=should_cancel, category_uid=cat_uid):
                sid = str(it.get("series_id"))
                rec = merged.get(sid)
                if rec is None:
                    rec = kakao_api.landing_item_to_title(it)
                    rec["weekdays"] = []
                    merged[sid] = rec
                rec["new"] = True
        except Exception as e:  # noqa: BLE001
            log("카카오페이지 신작 목록 수집 실패: %s" % e)

    ss.save_job_state({"message": "카카오페이지 목록 반영 중"})
    patch = _merge_scan_result(cfg, merged, log=log)
    _apply_waitfree_autosubscribe(cfg, patch, log=log)
    log("카카오페이지 요일별 스캔 완료: %d개 작품" % len(patch))
    ss.save_job_state({"message": "카카오페이지 표지 채우는 중"})
    _fill_missing_thumbnails(session, log=log, should_cancel=should_cancel)
    ss.save_job_state({"message": "카카오페이지 요일별 목록 수집 완료: %d개 작품" % len(patch)})
    return {"scanned": len(patch)}


def run_kakao_scan_finished(cfg, log=print, should_cancel=None, max_pages=200):
    """완결(tab 12) 전체 목록. 수천 개라 네이버 완결 스캔과 같은 시각에 따로 돈다."""
    session = build_session_from_cfg(cfg)
    items = []
    for cat_uid, cat_label in _scan_categories(cfg):
        ss.save_job_state({"message": "카카오페이지 %s 완결 목록 수집 중" % cat_label})
        try:
            items += kakao_api.fetch_landing_all(session, tab_uid=kakao_api.TAB_FINISHED,
                                                 max_pages=max_pages, should_cancel=should_cancel,
                                                 category_uid=cat_uid)
        except Exception as e:  # noqa: BLE001
            log("카카오페이지 %s 완결 목록 수집 실패: %s" % (cat_label, e))
    merged = {}
    for it in items:
        rec = kakao_api.landing_item_to_title(it)
        rec["status"] = "완결"
        merged[str(it.get("series_id"))] = rec
    patch = _merge_scan_result(cfg, merged, log=log, finished_scan=True)
    log("카카오페이지 완결 스캔 완료: %d개 작품" % len(patch))
    _fill_missing_thumbnails(session, log=log, should_cancel=should_cancel)
    ss.save_job_state({"message": "카카오페이지 완결 목록 수집 완료: %d개 작품" % len(patch)})
    return {"scanned": len(patch)}


# ---------------------------------------------------------------------------
# 등록 / 해제
# ---------------------------------------------------------------------------
def add_series(cfg, text, log=print):
    """URL 또는 작품 번호로 등록. 반환: (ok, message, series_id)"""
    sid = kakao_api.parse_series_id(text)
    if not sid:
        return False, "카카오페이지 작품 URL(page.kakao.com/content/숫자) 또는 작품 번호를 입력하세요.", None
    existing = ss.get_kakao_title(sid)
    session = build_session_from_cfg(cfg)
    info = kakao_api.fetch_series_info(session, sid)
    if not info.get("title") and not existing:
        return False, "작품 정보를 찾지 못했습니다(series_id=%s). 번호를 확인해주세요." % sid, None
    if _is_novel(info) and not novel_enabled(cfg):
        return False, ("'%s'은(는) 카카오페이지 웹소설입니다. [설정] > [카카오페이지]에서 "
                       "'카카오 웹소설 사용'을 켜야 등록할 수 있습니다." % info.get("title", sid)), None
    patch = _info_patch(info)
    if existing and patch.get("title") and patch["title"] != existing.get("title"):
        _migrate_title_folder(series_root(cfg, existing), existing.get("title"), patch["title"], sid, log=log)
    patch.setdefault("title", (existing or {}).get("title") or sid)
    patch.update({"subscribed": True, "unsubscribed": False, "excluded": False,
                  "last_seen_at": time.time()})
    if not existing:
        patch.setdefault("weekdays", [])
        patch["added_at"] = time.time()
        patch["last_downloaded_no"] = None
    ss.upsert_kakao_title({sid: patch})
    log("카카오페이지 작품 등록: %s (series_id=%s)" % (patch.get("title"), sid))
    return True, "등록됨: %s" % patch.get("title"), sid


# ---------------------------------------------------------------------------
# 다운로드
# ---------------------------------------------------------------------------
def _outbox_nos(temp_root, sid):
    """라이브러리로 옮기는 중(또는 옮기기에 실패해 남은) 회차 zip - 이미 받은 것으로 본다"""
    return _existing_nos(os.path.join(temp_root, "_outbox", str(sid)))


def _existing_nos(series_dir):
    nos = set()
    try:
        for f in os.listdir(series_dir):
            m = kavita_yaml._EP_NO_RE.search(f)
            low = f.lower()
            if m and ((low.endswith(".zip") and "#" in f) or low.endswith(".epub")):
                nos.add(int(m.group(1)))
    except OSError:
        pass
    return nos


def download_series(cfg, session, sid, log=print, full=False, cancel_check=None,
                    on_progress=None, only_nos=None, force=False, account=1, extra=False, skip_nos=None, yaml=True,
                    manual=False, charge_ref=None):
    """작품 하나의 볼 수 있는 미보유 회차를 받는다.
    full=True(수동 '지금 다운로드'): 미보유 회차를 전부 시도.
    full=False(자동): 새 회차 + 이미 대여/소장 표시된 회차 + (옵션)기다무만 시도.
    account: 계정 번호(기다무 사용 시각 기록용). skip_nos: 앞 계정이 이번에 받은 회차(파일이 아직 폴더에 안 보여도 다시 받지 않게).
    extra=True: 추가 계정으로 남은 회차만 다시 시도하는 실행
    (작품 정보 갱신 생략, 결과 문구는 계정 1의 결과 뒤에 덧붙임).
    반환 dict: downloaded, locked, failures(list), auth_expired, cancelled, waitfree_used"""
    res = {"downloaded": 0, "locked": 0, "failures": [], "auth_expired": False,
           "cancelled": False, "waitfree_used": 0, "done_nos": []}
    t = dict(ss.get_kakao_title(sid) or {})
    if not t:
        return res
    log = _title_log(log, cfg, t, account)

    # 작품 정보는 하루 한 번만 갱신(예전 버전에서 잘못 저장된 정보는 즉시 갱신)
    if not extra and (int(t.get("info_version") or 0) < INFO_VERSION or
                      time.time() - float(t.get("info_fetched_at") or 0) > 24 * 3600):
        t = _refresh_info(cfg, session, sid, t, log=log)

    title = t.get("title") or sid
    is_novel = _is_novel(t)
    if is_novel and not novel_enabled(cfg):
        ss.upsert_kakao_title({sid: {"last_result": "웹소설 - [설정] > [카카오페이지] '카카오 웹소설 사용'이 꺼져 있어 받지 않음",
                                     "last_result_at": time.time()}})
        log("%s: 웹소설 사용이 꺼져 있어 건너뜀" % title)
        return res
    root = series_root(cfg, t)
    temp_root = kakao_temp_root(cfg)
    fz = _num(cfg, "FOLDER_ZERO_FILL", 4)

    from . import pipeline as _pl
    blocked = adult_block_reason(cfg, t) or (_pl.genre_block_msg(cfg, t) if _pl.bl_blocked(cfg, t) else None)
    if blocked:
        # 성인 작품인데 쿠키가 없거나, 지금 쿠키로 이미 성인 인증 실패를 확인한 작품 -
        # 회차 목록/이미지 요청 자체를 하지 않는다
        log("%s: %s - 건너뜀" % (title, blocked))
        ss.upsert_kakao_title({sid: {"last_result": blocked, "last_result_at": time.time()}})
        res["adult_blocked"] = True
        return res

    # 새 회차만 빠르게 확인할 수 있는 조건: 자동 실행 + 이미 전체 목록을 현재 번호 규칙으로
    # 본 적이 있음 + 앞쪽 회차를 볼 필요가 있는 이용권 옵션이 꺼져 있음 + 최근 일주일 안에 전체 확인함.
    # 이 경우 최신 순으로 받다가 이미 아는 회차에서 멈춘다(대부분 요청 1번).
    incremental = (not full and t.get("ep_numbering") == EP_NUMBERING and t.get("max_order_seen")
                   and not cfg.get("KAKAO_USE_WAITFREE") and not cfg.get("KAKAO_USE_OWNED_TICKETS")
                   and time.time() - float(t.get("last_full_list_at") or 0) < INCREMENTAL_FULL_EVERY)
    try:
        if incremental:
            episodes = kakao_api.fetch_episode_list(
                session, sid, log=log, series_title=title,
                newer_than_order=int(t["max_order_seen"]), max_regular_no=t.get("max_regular_no"))
        else:
            episodes = kakao_api.fetch_episode_list(session, sid, log=log, series_title=title)
    except kakao_api.KakaoAuthExpired as e:
        log("%s: %s" % (title, e))
        res["auth_expired"] = True
        ss.upsert_kakao_title({sid: {"last_result": "쿠키 만료로 회차 목록 조회 실패",
                                     "last_result_at": time.time()}})
        return res
    except Exception as e:  # noqa: BLE001
        log("%s: 회차 목록 조회 실패 - %s" % (title, e))
        res["failures"].append({"title": title, "title_id": sid, "episode_no": None,
                                "error": "회차 목록 조회 실패: %s" % e})
        ss.upsert_kakao_title({sid: {"last_result": "회차 목록 조회 실패: %s" % e,
                                     "last_result_at": time.time()}})
        return res
    if incremental and not episodes:
        ss.upsert_kakao_title({sid: {"last_result": "새 회차 없음", "last_result_at": time.time(),
                                     "last_checked_at": time.time(),
                                     "checked_slide_dt": t.get("last_slide_added_dt") or ""}})
        return res
    if not episodes:
        log("%s: 회차 목록이 비어 있음" % title)
        ss.upsert_kakao_title({sid: {"last_result": "회차 목록이 비어 있음", "last_result_at": time.time()}})
        return res

    # 이번에 본 최대 순번/본편 최대 번호 기록(다음 빠른 확인의 기준)
    seen_patch = {"max_order_seen": max([ep["order"] for ep in episodes] + [int(t.get("max_order_seen") or 0)])}
    regular = [ep["no"] for ep in episodes if ep["no"] < kakao_api.SPECIAL_EP_BASE]
    if regular:
        seen_patch["max_regular_no"] = max(regular + [int(t.get("max_regular_no") or 0)])
    if not incremental:
        seen_patch["last_full_list_at"] = time.time()
    ss.upsert_kakao_title({sid: seen_patch})
    t.update(seen_patch)

    if t.get("ep_numbering") != EP_NUMBERING:
        old_map = kakao_api.legacy_numbers_v1(episodes) if t.get("ep_numbering") == "subtitle" else None
        _renumber_existing_files(root, title, sid, episodes,
                                 _num(cfg, "FOLDER_ZERO_FILL", 4), log=log, old_map=old_map)
        done = _existing_nos(downloader.title_dir(root, title, sid))
        ss.forget_received("kakao", sid)   # 회차 번호 매기는 방식이 바뀜 - 받은 기록도 새 번호(폴더의 파일)로 다시
        ss.mark_received("kakao", sid, done)
        real = [n for n in done if n < kakao_api.SPECIAL_EP_BASE]
        renum = {"ep_numbering": EP_NUMBERING, "checked_no": 0,
                 "last_downloaded_no": max(real) if real else None}
        ss.upsert_kakao_title({sid: renum})
        t.update(renum)

    rd = kavita_yaml.release_date_from_episodes(episodes) if not incremental else ""
    patch = {"last_checked_at": time.time()}
    if not incremental:
        patch["episode_count"] = len(episodes)
    else:
        patch["episode_count"] = max(int(t.get("episode_count") or 0), int(t.get("max_order_seen") or 0))
    if rd and (not t.get("release_date") or rd < t["release_date"]):
        patch["release_date"] = rd
    ss.upsert_kakao_title({sid: patch})
    t.update(patch)

    series_dir = downloader.title_dir(root, title, sid)
    # 동영상만 있는 회차는 받은 것으로 친다 (파일은 없지만 빠진 회차로 보지 않음)
    on_disk = _existing_nos(series_dir)
    if on_disk:
        ss.mark_received("kakao", sid, on_disk)   # 폴더에 있는 회차도 기록에 (나중에 지우거나 옮겨도 다시 안 받게)
    # 받은 기록: 받았다가 사용자가 지우거나 다른 곳으로 옮긴 회차도 받은 것으로 본다 (강제 다시 받기만 예외)
    have = (on_disk | _outbox_nos(temp_root, sid) | set(int(n) for n in t.get("video_nos") or [])
            | ss.received_nos("kakao", sid))
    checked_no = int(t.get("checked_no") or 0)
    use_waitfree = bool(cfg.get("KAKAO_USE_WAITFREE", False))

    # 회차 목록 API가 회차마다 무료(is_free)/대여·소장(purchase_info) 여부를 알려주므로
    # 볼 수 있는 회차만 요청한다. 유료 구간을 회차마다 끝까지 두들기던 문제 수정.
    # - 무료 또는 이미 대여/소장한 회차: 받음
    # - 그 외(유료): 요청하지 않음. 단, 기다무 대여권 사용이 켜져 있으면 가장 앞
    #   유료 회차 1개만 대여권으로 시도
    # - 예전에 "받을 수 없는 회차"(동영상 트레일러 등)로 확인된 회차는 다시 시도 안 함
    skip_pids = set(t.get("skip_pids") or [])
    has_cookie = bool((cfg.get("KAKAO_COOKIE") or "").strip())
    # 처음 구독한 작품은 "최신 N화만 받기" 설정에 따라 볼 수 있는 회차 중 최신 N개만 받고,
    # 그 기준 순번(min_order)을 기억해 이후 실행에서도 그 이전 회차는 받지 않는다.
    # 카드의 "다운로드"(full)나 "다시 확인"은 이 제한을 무시하고 전부 받는다.
    initial_n = _num(cfg, "INITIAL_EPISODES_LIMIT", 0)
    min_order = None if full else t.get("min_order")
    if (not full and initial_n > 0 and min_order is None and t.get("last_downloaded_no") is None
            and not have):
        acc = [ep for ep in episodes if (ep["free"] or ep["rented"]) and ep.get("product_id")
               and ep["product_id"] not in skip_pids]
        if len(acc) > initial_n:
            min_order = acc[-initial_n].get("order", acc[-initial_n]["no"])
            ss.upsert_kakao_title({sid: {"min_order": min_order}})
            log("%s: 처음 구독한 작품이라 볼 수 있는 %d화 중 최신 %d화만 받음" % (title, len(acc), initial_n))
    # [선택 회차 다운로드]: 고른 회차만 대상으로 아래 대여권 규칙(기다무·보유 대여권)을 똑같이 적용한다.
    # force면 이미 받은 회차도 지우고 다시 받는다.
    only = set(int(n) for n in only_nos) if only_nos else None
    targets, locked_eps = [], []
    for ep in episodes:
        if skip_nos and ep["no"] in skip_nos:
            continue
        if only is not None:
            if ep["no"] not in only or not ep.get("product_id") or (ep["no"] in have and not force):
                continue
        elif ep["no"] in have or not ep.get("product_id") or ep["product_id"] in skip_pids:
            continue
        if min_order is not None and ep.get("order", ep["no"]) < min_order:
            continue
        if ep["free"] or ep["rented"]:
            targets.append(ep)
        else:
            locked_eps.append(ep)
    wait_ep = None
    # 기다무를 쓸 수 있는 계정인데 대여권으로 열 회차가 없는 작품(잠긴 회차가 기다무 대상이 아님 등)도
    # 확인한 시각을 남겨, 기다무 확인이 같은 작품을 1~5분마다 다시 붙잡지 않게 한다
    res["waitfree_none"] = bool(use_waitfree and has_cookie and only is None)
    # 이 계정 대여권이 아직 충전 전이면(마지막으로 쓴 시각 + 충전 주기 전) 시도하지 않는다. 다른 계정이 충전돼
    # 작품이 기다무 확인에 걸려도 계정1부터 차례로 돌기 때문에, 예전엔 충전 안 된 계정도 시도해서
    # 카카오가 '상품 정보를 찾을 수 없습니다(-205)'로 거절했다. 기록된 충전 시각은 그대로 둔다.
    # 자동 실행에서는 '긴 주기 기다무는 새벽에'도 지킨다 (직접 누른 다운로드는 시간대와 상관없이 씀).
    # charge_ref: 작품 처리를 시작할 때의 기록 - '1일 이상 기다무는 계정들이 모두 충전되면 같이 쓴다'를 계정 1이 방금 쓴
    # 기록으로 다시 계산하면 계정 2는 늘 '충전 전'(계정 1의 다음 충전까지)이 되어 대여권을 버렸다
    charge_at = (ready_at(cfg, charge_ref or t, account) if not (full or only is not None) else
                 (_ticket_at(t, account) + waitfree_period(t) if _ticket_at(t, account) else 0))
    if manual and use_waitfree and has_cookie and charge_at > time.time():
        # 직접 누른 다운로드는 기록된 충전 시각을 믿지 않고 시도한다 - 기록은 이 프로그램이 쓴 시각 기준이라
        # 앱·웹에서 직접 읽었거나 충전 시각을 고르게 펴며 뒤로 미룬 계정은 실제로는 이미 충전돼 있을 수 있다
        # (실패하면 카카오가 거절할 뿐 대여권은 쓰이지 않음)
        if any(ep["waitfree_ok"] for ep in locked_eps):
            log("%s: 기록상 기다무 대여권 충전 전(%s)이지만 직접 다운로드라 시도" % (
                title, time.strftime("%m-%d %H:%M", time.localtime(charge_at))))
        charge_at = 0
    if use_waitfree and has_cookie and charge_at > time.time():
        res["waitfree_none"] = False
        if any(ep["waitfree_ok"] for ep in locked_eps):
            am = _plan_am(cfg, t) and _ticket_at(t, account) + waitfree_period(t) <= time.time()
            log("%s: 기다무 대여권 %s (%s부터) - 이번엔 사용 안 함" % (
                title, "1일 이상 기다무는 오전(확인 계획)에 사용" if am else "충전 전",
                time.strftime("%m-%d %H:%M", time.localtime(charge_at))))
    elif use_waitfree and has_cookie:
        wait_ep = next((ep for ep in locked_eps if ep["waitfree_ok"]), None)
        if wait_ep:
            res["waitfree_none"] = False
            targets.append(wait_ep)
            targets.sort(key=lambda e: e.get("order", e["no"]))
    # 보유 대여권(이벤트/선물/쿠폰 등) 자동 사용 - 기본은 무료로 받은 대여권만,
    # "구매한 대여권도 사용"을 켜면 돈으로 산 대여권까지. 작품마다 보유 개수를 조회해
    # 그 수만큼 앞 회차부터 사용한다(보유 0장이면 유료 회차 요청 자체를 안 함).
    owned = {}
    ticket_eps = []
    allowed_types = list(kakao_api.FREE_RENT_TICKETS)
    if cfg.get("KAKAO_USE_PAID_TICKETS"):
        allowed_types += list(kakao_api.PAID_RENT_TICKETS)
    rest_locked = [ep for ep in locked_eps if ep is not wait_ep]
    if cfg.get("KAKAO_USE_OWNED_TICKETS") and has_cookie and rest_locked:
        try:
            counts, raw = kakao_api.fetch_my_tickets(session, sid)
            owned = {k: v for k, v in counts.items() if k in allowed_types}
            if owned:
                log("%s: 보유 대여권 %s" % (title, ", ".join(
                    "%s %d장" % (kakao_api.TICKET_NAMES.get(k, k), v) for k, v in owned.items())))
            elif counts:
                log("%s: 보유 이용권 %s - 사용 허용 대상 아님(설정 확인)" % (title, counts))
            elif raw and (raw.get("result_code") not in (0, "0", None)):
                log("%s: 대여권 조회 응답 - %s" % (title, json.dumps(raw, ensure_ascii=False)[:300]))
        except kakao_api.KakaoAuthExpired:
            raise
        except Exception as e:  # noqa: BLE001
            log("%s: 보유 대여권 조회 실패(무시) - %s" % (title, e))
        n_tickets = sum(owned.values())
        cap_t = _num(cfg, "MAX_NEW_EPISODES_PER_TITLE", 10) if not full else 0
        if cap_t:
            n_tickets = min(n_tickets, cap_t)
        for ep in rest_locked[:n_tickets]:
            ep["use_owned"] = True
            ticket_eps.append(ep)
        if ticket_eps:
            targets.extend(ticket_eps)
            targets.sort(key=lambda e: e.get("order", e["no"]))
    if only is not None:
        # 대여권을 배정받지 못한 유료 회차도 고른 것이면 한 번 시도한다(앱에서 방금 대여했을 수 있음)
        targets.extend(ep for ep in locked_eps if ep not in targets)
        targets.sort(key=lambda e: e.get("order", e["no"]))
    res["locked"] = len(locked_eps) - (1 if wait_ep else 0) - len(ticket_eps)
    if only is not None:
        res["locked"] = 0  # 고른 유료 회차는 모두 시도하므로, 실제로 열지 못한 것만 아래에서 센다
    res["paid_total"] = len(locked_eps)
    res["tickets_used"] = 0

    def _update_yaml(final=True):
        # 회차 zip이 하나라도 있으면 kavita.yaml 생성/갱신(내용이 같으면 파일은 그대로).
        # 여러 계정으로 받는 중(yaml=False)이면 작품 처리 끝에 한 번만 쓰도록 표시만 한다(download_series_all)
        if final and not yaml:
            res["yaml_due"] = True
            return
        if cfg.get("GENERATE_KAVITA_YAML", True):
            kavita_yaml.write_kavita_yaml(
                root, sid, session=session,
                embed_cover=bool(cfg.get("KAVITA_YAML_EMBED_COVER", True)),
                log=log, platform=yaml_platform(t))

    # 대여권으로 열 회차가 없으면(남은 잠긴 회차가 최신 10화 등 기다무 대상이 아님) 주기와 상관없이 하루 뒤에 다시 본다.
    # 대여권 시각은 건드리지 않는다(실제 충전 시각 그대로 - 열 회차가 생기면 바로 씀).
    idle_patch = {"waitfree_idle_until": time.time() + WAITFREE_IDLE_SEC} if res.get("waitfree_none") else {}
    if not targets and extra:
        # 추가 계정으로도 열 회차가 없음 - 계정 1의 결과 문구는 그대로 둔다
        ss.upsert_kakao_title({sid: dict(idle_patch, **_locked_patch(t, locked_eps, only, incremental))})
        return res
    if not targets:
        msg = "받을 회차 없음(보유 %d화" % len(have)
        if locked_eps:
            msg += ", 유료 %d화는 건너뜀" % len(locked_eps)
        msg += ")"
        done = {} if only is not None else {"checked_slide_dt": t.get("last_slide_added_dt") or ""}
        ss.upsert_kakao_title({sid: dict(idle_patch, last_result=msg, last_result_at=time.time(),
                                         **dict(done, **_locked_patch(t, locked_eps, only, incremental)))})
        # 예전에 받아둔 회차만 있고 kavita.yaml이 없던 작품도 여기서 만들어진다
        _update_yaml()
        return res
    log("%s: 받을 회차 %d개 (보유 %d / 유료라 건너뜀 %d / 전체 %d)%s" % (
        title, len(targets), len(have), res["locked"], len(episodes),
        (" + 기다무 대여권 1회 시도(%d화)" % wait_ep["no"] if wait_ep else "") +
        (" + 보유 대여권 %d장 사용 예정" % len(ticket_eps) if ticket_eps else "")))

    if cfg.get("GENERATE_SERIES_JSON", True):
        downloader.write_series_json(root, title, sid, _series_json_meta(t, sid), log=log)

    comicinfo_on = bool(cfg.get("GENERATE_COMICINFO_XML", True))
    cover_url = (t.get("cover_url") or t.get("thumbnail")) if cfg.get("ADD_COVER_AS_FIRST_PAGE", True) else None
    last_ok = t.get("last_downloaded_no")
    prev_last_no = last_ok         # 새 회차 알림: 이전에 받은 마지막 회차보다 뒤인 것만 알림
    notice_eps = []
    max_checked = checked_no
    locked_run = 0
    ticket_available = use_waitfree
    # 자동 실행은 작품당 1회 실행에 받는 회차 수를 네이버와 같은 설정으로 제한
    cap = 0 if full else _num(cfg, "MAX_NEW_EPISODES_PER_TITLE", 10)

    empty_eps = []   # 받을 본문이 없어 받은 것으로 친 회차 [(회차 번호, 부제, 까닭)] - 끝나고 알림

    def _mark_empty(ep, no, why, err):
        nonlocal max_checked, last_ok
        log("%s %s(%s): %s라 받을 것이 없음 - 받은 것으로 보고 다음 회차로 (%s)" % (
            title, _ep_label(no), ep.get("subtitle", ""), why, err))
        res["skipped"] = res.get("skipped", 0) + 1
        skip_pids.add(ep["product_id"])
        video_nos = sorted(set((ss.get_kakao_title(sid) or t).get("video_nos") or []) | {no})
        ss.upsert_kakao_title({sid: {"skip_pids": sorted(skip_pids), "video_nos": video_nos}})
        max_checked = max(max_checked, ep.get("order", no))
        if no < kakao_api.SPECIAL_EP_BASE and (last_ok is None or no > last_ok):
            last_ok = no
        empty_eps.append(("특별 회차" if no >= kakao_api.SPECIAL_EP_BASE else no, ep.get("subtitle"), why))
        ss.append_history({"type": "skipped_empty", "source": "manual" if (full or only_nos) else "auto",
                           "platform": yaml_platform(t), "title_id": sid, "title": title, "episode_no": no,
                           "subtitle": ep.get("subtitle"), "error": "%s - 받은 것으로 처리" % why})

    for i, ep in enumerate(targets):
        if cancel_check and cancel_check():
            res["cancelled"] = True
            break
        if cap and res["downloaded"] >= cap:
            log("%s: 이번 실행 상한(%d화) 도달 - 나머지는 다음 실행 때" % (title, cap))
            res["capped"] = True
            break
        if on_progress:
            on_progress(i, len(targets), "%s %d화" % (title, ep["no"]))
        no, pid = ep["no"], ep["product_id"]
        opened = None   # 이 회차를 무엇으로 열었는지 (이력에 남김): 기다무 / 보유 대여권 이름
        late = None     # 기다무: 충전 예정 시각보다 몇 초 늦게 썼는지 (처음 쓰는 작품은 예정 시각을 몰라 None)

        def _images(pid=pid):
            return kakao_api.fetch_episode_images(session, sid, pid)

        def _try_download():
            if is_novel:
                return _download_novel_episode(cfg, session, root, title, sid, ep, t, force=force, log=log)
            # 다시 받기(force)는 기존 파일을 먼저 지우므로, 받을 수 있는 회차인지 지우기 전에 확인한다
            urls = _images() if force else None
            return downloader.download_episode(
                session, root, temp_root, title, sid, no,
                image_zero_fill=_num(cfg, "IMAGE_ZERO_FILL", 4), folder_zero_fill=fz,
                max_concurrent=_num(cfg, "MAX_CONCURRENT_DOWNLOADS", 5),
                delay_seconds=_num(cfg, "DELAY_SECONDS", 1.0),
                timeout=_num(cfg, "REQUEST_TIMEOUT_SECONDS", 15), log=log,
                image_list_func=(lambda: urls) if urls else _images, referer=kakao_api.BASE + "/", force=force)

        try:
            try:
                ok, skipped, cnt, err = _try_download()
            except kakao_api.KakaoNotPurchased:
                if ((ep is wait_ep and ticket_available) or (ep.get("use_owned") and any(v > 0 for v in owned.values()))) \
                        and kakao_api.encrypted_recently():
                    raise kakao_api.KakaoEncrypted(kakao_api.ENCRYPTED_MSG + " - 대여권을 쓰지 않음")
                if ep is wait_ep and ticket_available:
                    log("%s %d화: 기다무 대여권 사용 시도" % (title, no))
                    if not kakao_api.use_waitfree_ticket(session, pid):
                        ticket_available = False  # 대기 시간 미충족 등 - 이번 실행엔 더 시도 안 함
                        log("%s %d화: 기다무 대여권 사용 실패 - %s" % (
                            title, no, getattr(session, "kakao_ticket_detail", "")))
                        res["waitfree_failed"] = True
                        raise
                    ticket_available = False       # 작품당 실행 1회에 1장
                    res["waitfree_used"] += 1
                    opened = waitfree_label(t)
                    late = waitfree_late(t, account, cfg=cfg)
                    log("%s %d화: 기다무 대여권 사용%s" % (title, no, "" if late is None else " (충전 후 %s)" % late_text(late)))
                elif ep.get("use_owned") and any(v > 0 for v in owned.values()):
                    try:
                        ready, _raw = kakao_api.ready_ticket_types(session, pid)
                    except kakao_api.KakaoAuthExpired:
                        raise
                    except Exception:  # noqa: BLE001
                        ready = []
                    choice = next((tt for tt in allowed_types if owned.get(tt, 0) > 0
                                   and (not ready or tt in ready)), None)
                    if not choice:
                        owned.clear()   # 이 회차에 쓸 수 있는 보유 대여권 없음 - 이후도 시도 안 함
                        raise
                    log("%s %d화: 보유 %s 사용" % (title, no, kakao_api.TICKET_NAMES.get(choice, choice)))
                    if not kakao_api.use_ticket(session, pid, choice):
                        log("%s %d화: %s 사용 실패 - 이 종류는 이번 실행에서 더 쓰지 않음" % (
                            title, no, kakao_api.TICKET_NAMES.get(choice, choice)))
                        owned.pop(choice, None)
                        raise
                    owned[choice] -= 1
                    res["tickets_used"] += 1
                    opened = kakao_api.TICKET_NAMES.get(choice, choice)
                else:
                    raise
                ok, skipped, cnt, err = _try_download()
        except kakao_api.KakaoAuthExpired as e:
            log("%s: %s" % (title, e))
            res["auth_expired"] = True
            break
        except kakao_api.KakaoAdultRequired as e:
            reason = ("성인 인증 필요 - 성인 인증된 카카오 계정의 로그인 쿠키가 있어야 받을 수 있음"
                      if not has_cookie else
                      "성인 인증 실패 - 현재 쿠키의 계정이 성인 인증되지 않았거나 쿠키 만료")
            log("%s: %s (%s) - 이 작품은 중단" % (title, reason, e))
            hashes = set(_adult_hashes(ss.get_kakao_title(sid) or t))
            hashes.add(kakao_api._cookie_hash(cfg.get("KAKAO_COOKIE")))
            ss.upsert_kakao_title({sid: {"adult_block_hashes": sorted(hashes)}})
            res["adult_blocked"] = True
            res["adult_reason"] = reason
            break
        except kakao_api.KakaoEncrypted as e:
            # 다른 회차·작품도 마찬가지이므로 여기서 멈춘다 (받은 회차로 기록하지 않아 풀리면 다시 받는다)
            log("%s %d화: %s - 받기를 멈춤" % (title, no, e))
            res["failures"].append({"title": title, "title_id": sid, "episode_no": no, "error": str(e), "encrypted": True})
            res["encrypted"] = True
            break
        except kakao_api.KakaoSkip as e:
            # 받을 그림·글이 없는 회차(동영상만 있음, 서버가 '볼 수 없음' 코드로 답하는 트레일러 등):
            # 받은 것으로 보고(마지막 받은 회차를 넘김) 다음부터 시도 안 함 + 알림
            _mark_empty(ep, no, "동영상만 있는 회차" if isinstance(e, kakao_api.KakaoVideoOnly) else "받을 수 없는 회차", e)
            continue
        except kakao_api.KakaoUnsupported as e:
            log("%s: %s - 이 작품은 중단" % (title, e))
            res["failures"].append({"title": title, "title_id": sid, "episode_no": no, "error": str(e)})
            break
        except kakao_api.KakaoNotPurchased as e:
            if isinstance(e, kakao_api.KakaoNoBody) and (ep.get("free") or ep.get("rented") or opened):
                # 무료·대여·소장 회차인데 그림·글이 없음 (공지·특별 회차 등) - 구매 문제가 아니다
                _mark_empty(ep, no, "본문 없는 회차", e)
                continue
            res["locked"] += 1
            locked_run += 1
            max_checked = max(max_checked, ep.get("order", no))
            if locked_run >= (MAX_CONSECUTIVE_LOCKED if not full else 20):
                log("%s: 볼 수 없는 회차가 연속 %d개 - 이번 실행은 여기까지" % (title, locked_run))
                break
            continue
        except Exception as e:  # noqa: BLE001
            res["failures"].append({"title": title, "title_id": sid, "episode_no": no, "error": str(e)})
            log("%s %d화 실패: %s" % (title, no, e))
            continue

        locked_run = 0
        max_checked = max(max_checked, ep.get("order", no))
        if not ok:
            res["failures"].append({"title": title, "title_id": sid, "episode_no": no, "error": err})
            log("%s %d화 실패: %s" % (title, no, err))
            continue

        if skipped:
            # 이미 받은 회차(라이브러리, 또는 라이브러리로 옮기는 중인 임시 폴더에 있음) - 새로 받은 것으로 세지 않고
            # 이력에도 남기지 않는다 (예전엔 매번 '받음'으로 기록돼 같은 회차가 이력에 계속 쌓였다)
            max_checked = max(max_checked, ep.get("order", no))
            if no < kakao_api.SPECIAL_EP_BASE and (last_ok is None or no > last_ok):
                last_ok = no
            continue
        if is_novel:
            c_ok, c_msg = True, ""     # 웹소설은 EPUB을 바로 만들어 저장함(압축 단계 없음)
        else:
            c_ok, _c_path, c_msg = downloader.compress_episode(
                root, temp_root, title, sid, no, folder_zero_fill=fz, log=log,
                zip_stored=bool(cfg.get("ZIP_STORED", True)), session=session, cover_url=cover_url,
                comicinfo_meta=_comicinfo_meta(t, ep, sid) if comicinfo_on else None)
        if not c_ok:
            res["failures"].append({"title": title, "title_id": sid, "episode_no": no,
                                    "error": "압축 실패: %s" % c_msg})
            continue
        res["downloaded"] += 1
        res["done_nos"].append(no)
        if no >= kakao_api.SPECIAL_EP_BASE:
            log("%s %s 완료 (%d장) - 회차 제목 '%s'에 'N화' 번호가 없어 특별 회차 번호 %d로 저장" % (
                title, _ep_label(no), cnt, ep.get("subtitle", ""), no))
            _record_special(series_dir, title, no, ep.get("subtitle", ""))
        elif is_novel:
            log("%s %d화 EPUB 저장 (%s)" % (title, no, "스캔본 - 페이지 그림" if cnt == 0 else "%d단어" % cnt))
        else:
            log("%s %d화 완료 (%d장)" % (title, no, cnt))
        # 예전엔 회차 하나 받을 때마다 갱신(표지 다운로드 포함)해서 너무 잦았다.
        # 이제는 작품 처리가 끝날 때 1번 + 긴 다운로드 대비 20화마다 1번만.
        if res["downloaded"] % 20 == 0:
            _update_yaml(final=False)
        ss.append_history({"type": "download",
                           "source": "manual" if (full or only_nos) else "auto",
                           "platform": yaml_platform(t),
                           "title_id": sid, "title": title, "episode_no": no,
                           "subtitle": ep.get("subtitle"), "image_count": cnt,
                           "unit": "words" if is_novel else "images",
                           # 어느 계정으로, 무엇으로 열었는지 (로그인 쿠키가 있을 때만)
                           "account": account if has_cookie else None,
                           "via": opened or ("대여·소장" if ep.get("rented") else ("무료" if ep.get("free") else None)),
                           "late_sec": late})
        if no < kakao_api.SPECIAL_EP_BASE and (last_ok is None or no > last_ok):
            last_ok = no
        if no < kakao_api.SPECIAL_EP_BASE and prev_last_no is not None and no > prev_last_no:
            notice_eps.append((no, ep.get("subtitle")))

    summary = "신규 %d화" % res["downloaded"]
    if res.get("adult_blocked"):
        summary = res.get("adult_reason") or "성인 인증 필요"
    if res.get("tickets_used"):
        summary += " / 보유 대여권 %d장 사용" % res["tickets_used"]
    if res["locked"]:
        summary += " / 유료라 건너뜀 %d화" % res["locked"]
    if res["failures"]:
        summary += " / 실패 %d" % len(res["failures"])
    if res["auth_expired"]:
        summary += " / 쿠키 만료"
    if res.get("encrypted"):
        summary += " / " + kakao_api.ENCRYPTED_MSG
    cur = ss.get_kakao_title(sid) or {}
    if extra:
        summary = "%s / 계정%d: %s" % (cur.get("last_result") or "", account, summary)
        if cur.get("last_downloaded_no") is not None and (last_ok is None or cur["last_downloaded_no"] > last_ok):
            last_ok = cur["last_downloaded_no"]
        max_checked = max(max_checked, int(cur.get("checked_no") or 0))
    done_patch = {"last_downloaded_no": last_ok, "last_result": summary, "last_result_at": time.time()}
    if not res.get("encrypted"):   # 도중에 멈췄으면 잠긴 회차가 남았는지 모른다
        done_patch.update(_locked_patch(t, [None] * max(0, res["locked"]), only, incremental))
    if only is None:
        done_patch["checked_no"] = max_checked
    if res["downloaded"]:
        done_patch["last_new_at"] = time.time()   # 확인 계획: 받았으면 그날 오후 확인을 다시 하지 않음
    if res["waitfree_used"]:
        done_patch.update(_ticket_patch(sid, t, account, time.time()))
        done_patch["waitfree_idle_until"] = 0
    elif res.get("waitfree_failed"):
        # 카카오가 거절(아직 충전 전 등) - 실제 충전 시각을 모르므로 최대 1시간 뒤 다시 본다
        done_patch.update(_ticket_patch(sid, t, account, _waitfree_backoff(t)))
    elif res.get("waitfree_none"):
        # 대여권으로 열 회차가 없음(최신 10화뿐 등) - 하루 뒤에 다시 본다 (기록하지 않으면 주기마다 다시 붙잡는다)
        done_patch.update(idle_patch)
    if only is None and not res.get("capped") and not res["cancelled"] and not res["auth_expired"] \
            and not res.get("encrypted"):
        # 이번에 끝까지 확인했으니, 새 회차가 올라오기 전까지는 다시 안 봐도 됨
        done_patch["checked_slide_dt"] = t.get("last_slide_added_dt") or ""
    ss.upsert_kakao_title({sid: done_patch})

    _update_yaml()   # 작품 정보(완결 등)만 바뀐 경우도 반영
    if empty_eps:
        try:
            discord_notify.notify_empty_episodes(cfg, platform_label(t), title, empty_eps,
                                                 url="https://page.kakao.com/content/%s" % sid)
        except Exception as e:  # noqa: BLE001
            log("본문 없는 회차 알림 실패(무시): %s" % e)
    if notice_eps and discord_notify.wants_new_episode_notice(cfg, ss.get_kakao_title(sid) or t):
        try:
            discord_notify.notify_new_episodes(
                cfg, platform_label(t), title, notice_eps,
                url="https://page.kakao.com/content/%s" % sid,
                thumbnail=t.get("thumbnail"))
        except Exception as e:  # noqa: BLE001
            log("새 회차 디스코드 알림 실패(무시): %s" % e)
    return res


def account_session(cfg, n, cookie, log=print):
    """추가 계정 세션 (토큰 연장 + 로그인 확인). 쿠키가 만료됐거나 로그인 쿠키가 아니면 KakaoAuthExpired.
    로그인이 안 된 쿠키도 무료 회차는 받아져서, 확인하지 않으면 대여권만 조용히 못 쓰고 지나간다."""
    s = build_session_from_cfg(account_cfg(cfg, cookie))
    kakao_api.refresh_token(s, log=_prefixed(log, n))
    ok, detail = kakao_api.is_logged_in(s)
    if ok is False:
        raise kakao_api.KakaoAuthExpired("로그인되지 않은 쿠키 - 대여권·구매 회차를 쓸 수 없음 (%s). "
                                         "[설정] > 카카오웹툰 > 추가 계정 %d에 그 계정의 Cookie-Editor JSON을 다시 넣으세요"
                                         % (detail, n))
    return s


_busy = set()
_busy_lock = threading.Lock()


def download_series_all(cfg, session, sid, log=print, session_for=None, dead=None, **kw):
    """같은 작품을 두 작업이 동시에 받지 않게 한다 - 기다무 확인은 전체 실행 중에도 따로 돌기 때문.
    이미 다른 작업(전체 실행·기다무 확인·작품 다운로드)이 이 작품을 처리 중이면 건너뛴다(busy=True)."""
    sid = str(sid)
    with _busy_lock:
        if sid in _busy:
            log("%s: 다른 작업이 이 작품을 처리 중이라 이번엔 건너뜀" % ((ss.get_kakao_title(sid) or {}).get("title") or sid))
            return {"downloaded": 0, "locked": 0, "failures": [], "waitfree_used": 0, "tickets_used": 0,
                    "cancelled": False, "auth_expired": False, "busy": True}
        _busy.add(sid)
    try:
        res = _download_series_all(cfg, session, sid, log=log, session_for=session_for, dead=dead, **kw)
        _notify_encrypted(cfg, res, log=log)
        return res
    finally:
        with _busy_lock:
            _busy.discard(sid)


_encrypted_lock = threading.Lock()


def _notify_encrypted(cfg, res, log=print):
    """암호화로 받을 수 없음 알림: 처음 보였을 때 1번만. 다시 받아지면 표시를 지워 다음에 또 알린다."""
    encrypted = bool(res.get("encrypted"))
    if not encrypted and not res.get("downloaded"):
        return
    with _encrypted_lock:
        if bool(ss.load_job_state().get("kakao_encrypted_notified")) == encrypted:
            return
        ss.save_job_state({"kakao_encrypted_notified": encrypted})
    if not encrypted:
        return
    try:
        discord_notify.notify(cfg, "🔒 카카오페이지 받기 중단",
                              "카카오가 회차 본문을 암호화해 보내 웹툰·웹소설을 받을 수 없습니다. "
                              "깨진 파일이 되지 않게 저장하지 않고, 대여권도 쓰지 않습니다. "
                              "[설정] > [카카오페이지]에서 자동 실행과 기다무 대여권 자동 사용을 꺼 두세요.",
                              color=discord_notify.COLOR_ERROR)
    except Exception as e:  # noqa: BLE001
        log("카카오 암호화 알림 실패(무시): %s" % e)


def _download_series_all(cfg, session, sid, log=print, session_for=None, dead=None, **kw):
    """계정 1로 받은 뒤, 아직 잠긴 회차가 남았거나 성인 인증으로 막혔으면 추가 계정으로 차례로 다시 시도한다.
    session_for(n, cookie): 추가 계정 세션을 주는 함수(없으면 매번 만든다). dead: 이번 실행에서 만료로 뺀 계정 번호 집합.
    force(선택 회차 다시 받기)는 계정 1에만 적용한다 - 추가 계정은 force 없이 아직 없는 회차만 채운다
    (계정 1이 방금 다시 받은 회차를 또 지우고 받지 않게)."""
    defer = bool(kw.pop("defer_yaml", False))   # 기다무가 밀린 동안: yaml은 모아 뒀다가 (flush_pending_yaml)
    extras = extra_accounts(cfg)
    if extras and "charge_ref" not in kw:   # 계정마다 같은 '처리 시작 때' 충전 기록으로 판단
        kw["charge_ref"] = dict(ss.get_kakao_title(str(sid)) or {})
    # 계정이 여럿이면 kavita.yaml은 계정마다 쓰지 않고 작품 처리가 끝난 뒤 한 번만 쓴다
    # (예전엔 계정 1·2가 각각 회차를 받고 각각 yaml을 다시 써서, 작품 하나에 yaml 쓰기·업로드가 두 번이었다)
    res = download_series(cfg, session, sid, log=log, yaml=not extras and not defer, **kw)
    if not extras:
        if defer and res.get("yaml_due"):
            _yaml_pending_add(sid)
        return res
    yaml_due = bool(res.get("yaml_due"))
    kw = dict(kw, force=False)
    cancel_check = kw.get("cancel_check")
    for n, cookie in extras:
        if res.get("cancelled") or res.get("encrypted") or (cancel_check and cancel_check()):
            break
        if not (res.get("locked") or res.get("adult_blocked")):
            break  # 더 열 회차가 없음
        if dead is not None and n in dead:
            continue
        acfg = account_cfg(cfg, cookie)
        try:
            s = session_for(n, cookie) if session_for else account_session(cfg, n, cookie, log=log)
        except kakao_api.KakaoAuthExpired as e:
            log("[카카오:계정%d] 쿠키 만료·로그인 안 됨 - 이번 실행에서는 이 계정을 건너뜀 (%s)" % (n, e))
            if dead is not None:
                dead.add(n)
            res.setdefault("expired_accounts", []).append(n)
            continue
        r = download_series(acfg, s, sid, log=log, account=n, extra=True, yaml=False,
                            skip_nos=set(res.get("done_nos") or []), **kw)
        yaml_due = yaml_due or bool(r.get("yaml_due"))
        res["done_nos"] = list(res.get("done_nos") or []) + list(r.get("done_nos") or [])
        if not session_for:
            kakao_api.save_session_cookies(s)
        for k in ("downloaded", "waitfree_used", "tickets_used"):
            res[k] = res.get(k, 0) + r.get(k, 0)
        res["failures"].extend(r["failures"])
        res["locked"] = r["locked"] if not r.get("adult_blocked") else res.get("locked", 0)
        res["adult_blocked"] = bool(r.get("adult_blocked"))
        if r.get("cancelled"):
            res["cancelled"] = True
        if r.get("encrypted"):
            res["encrypted"] = True
        if r.get("auth_expired"):
            log("[카카오:계정%d] 쿠키 만료 - 이번 실행에서는 이 계정을 건너뜀" % n)
            if dead is not None:
                dead.add(n)
            res.setdefault("expired_accounts", []).append(n)
    if yaml_due and defer:
        _yaml_pending_add(sid)
    elif yaml_due:
        update_yaml(cfg, sid, session, log=log)
    return res


def update_yaml(cfg, sid, session, log=print):
    """작품의 kavita.yaml 생성/갱신 (download_series 안의 _update_yaml과 같음)"""
    t = ss.get_kakao_title(sid)
    if not t or not cfg.get("GENERATE_KAVITA_YAML", True):
        return
    kavita_yaml.write_kavita_yaml(series_root(cfg, t), sid, session=session,
                                  embed_cover=bool(cfg.get("KAVITA_YAML_EMBED_COVER", True)),
                                  log=log, platform=yaml_platform(t))


def _notify_expired_accounts(cfg, expired, log=print):
    """추가 계정 쿠키 만료 알림: 계정마다 만료가 처음 보였을 때 1번만"""
    state = ss.load_job_state()
    for n, _c in extra_accounts(cfg):
        key = "kakao_cookie_expired_notified_%d" % n
        now_expired = n in expired
        if now_expired and not state.get(key):
            discord_notify.notify(cfg, "🍪 카카오페이지 계정%d 쿠키 만료" % n,
                                  "추가 계정 %d의 로그인 쿠키가 만료된 것으로 보입니다. "
                                  "[설정] > 카카오웹툰 > 추가 계정에서 쿠키를 새로 넣어주세요." % n,
                                  color=discord_notify.COLOR_WARN)
        if bool(state.get(key)) != now_expired:
            ss.save_job_state({key: now_expired})


def run_kakao_cycle(cfg, log=print, manage_job=False):
    """구독 중인 카카오페이지 작품 전체를 확인한다(자동 사이클/'카카오 전체 실행')."""
    total = {"downloaded": 0, "locked": 0, "failures": [], "waitfree_used": 0,
             "auth_expired": False, "cancelled": False, "encrypted": False}
    try:
        downloader.flush_outbox(kakao_temp_root(cfg), log=log)
        for old_root in ss.temp_roots_old(cfg):   # 임시 경로를 바꾸기 전에 남은 것도
            downloader.flush_outbox(os.path.join(old_root, "kakao"), log=log)
    except Exception as e:  # noqa: BLE001
        log("카카오: 남은 zip 정리 실패(무시): %s" % e)
    if not accounts(cfg):
        log("카카오페이지: 로그인 쿠키가 없어 무료 회차만 시도합니다.")
    elif extra_accounts(cfg):
        log("카카오페이지: 계정 %d개 사용 (계정 1로 받은 뒤 남은 유료 회차를 추가 계정으로 다시 시도)" % len(accounts(cfg)))
    titles = {k: v for k, v in ss.load_kakao_titles().items()
              if v.get("subscribed") and not v.get("excluded") and not v.get("unsubscribed")
              and (not _is_novel(v) or novel_enabled(cfg))}
    if not titles:
        log("카카오페이지: 구독 중인 작품 없음")
        if manage_job:
            ss.save_job_state({"running": False, "stage": "done", "finished_at": time.time(),
                                "message": "카카오페이지: 구독 중인 작품 없음"})
        return total

    session = build_session_from_cfg(cfg)
    try:
        kakao_api.refresh_token(session, log=log)
    except kakao_api.KakaoAuthExpired as e:
        log("카카오페이지: %s" % e)
        total["auth_expired"] = True
    dead, extra_main = set(), {}
    for n, cookie in extra_accounts(cfg):  # 추가 계정 토큰 연장은 실행마다 한 번 (만료된 계정은 이번 실행에서 뺀다)
        try:
            extra_main[n] = account_session(cfg, n, cookie, log=log)
        except kakao_api.KakaoAuthExpired as e:
            log("[카카오:계정%d] 쿠키 만료·로그인 안 됨 - 이번 실행에서는 이 계정을 건너뜀 (%s)" % (n, e))
            dead.add(n)

    now = time.time()
    all_count = len(titles)
    from . import pipeline as _pl
    titles = {k: v for k, v in titles.items()
              if _pl.in_new_episode_scope(cfg, v, "kakao", now) and _needs_check(cfg, v, now)
              and not adult_block_reason_any(cfg, v) and not _pl.bl_blocked(cfg, v)}
    titles = _pl.filter_auto_targets(cfg, titles, "kakao", log=log, label="카카오페이지: ")
    log("카카오페이지: 구독 %d개 중 이번에 확인할 작품 %d개(오늘 요일 연재작·매일+·새 회차가 올라온 작품 - 기다무 대여권은 5분마다 따로)" %
        (all_count, len(titles)))
    items = sorted(titles.items(), key=lambda kv: str(kv[1].get("title") or ""))
    lock = threading.Lock()
    tls = threading.local()
    done = {"n": 0}

    def _stop():
        return bool(ss.load_job_state().get("cancel_requested")) or total["auth_expired"] or total["encrypted"]

    def _one(sid, t):
        if _stop():
            total["cancelled"] = total["cancelled"] or bool(ss.load_job_state().get("cancel_requested"))
            return
        # 작업 스레드마다 별도 세션(토큰 연장된 쿠키는 위에서 저장해 둔 파일을 같이 씀)
        if getattr(tls, "session", None) is None:
            tls.session = build_session_from_cfg(cfg)
            if cfg.get("LOW_PRIORITY_MODE", True):
                downloader.lower_thread_priority(int(cfg.get("DOWNLOAD_NICE_LEVEL", 10)))
        with lock:
            done["n"] += 1
            n = done["n"]
        label = platform_label(t, with_kind=True)

        def _st(i, m, text, n=n, label=label):
            msg = "%s %s (%d/%d화)" % (label, text, i + 1, m) if m else "%s %s" % (label, text)
            ss.save_job_state({"kakao": {"msg": msg, "done": n, "total": len(items), "running": True}})

        _st(0, 0, "%s - 새 회차 확인 중" % t.get("title", sid))
        def _session_for(n, cookie):  # 추가 계정도 작업 스레드마다 별도 세션
            cache = getattr(tls, "accounts", None)
            if cache is None:
                cache = tls.accounts = {}
            if n not in cache:
                cache[n] = build_session_from_cfg(account_cfg(cfg, cookie))
            return cache[n]

        r = download_series_all(cfg, tls.session, sid, log=log, cancel_check=_stop, session_for=_session_for,
                                dead=dead, on_progress=lambda i, m, text: _st(i, m, text + " 받는 중"))
        with lock:
            for k in ("downloaded", "locked", "waitfree_used"):
                total[k] += r[k]
            total["failures"].extend(r["failures"])
            if r.get("encrypted"):
                total["encrypted"] = True
            elif r["cancelled"] and not total["encrypted"]:
                total["cancelled"] = True
            if r["auth_expired"]:
                total["auth_expired"] = True

    workers = max(1, min(10, _num(cfg, "PARALLEL_TITLES", 2)))
    try:
        if workers == 1:
            for sid, t in items:
                _one(sid, t)
                if total["cancelled"] or total["auth_expired"] or total["encrypted"]:
                    break
        else:
            log("카카오페이지: 작품 %d개를 동시에 처리합니다" % workers)
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="wtm_kakao") as ex:
                futs = [ex.submit(_one, sid, t) for sid, t in items]
                for f in as_completed(futs):
                    try:
                        f.result()
                    except Exception as e:  # noqa: BLE001
                        log("카카오 작품 처리 중 오류(다음 작품은 계속): %s" % e)
    finally:
        kakao_api.save_session_cookies(session)
        for s in extra_main.values():
            kakao_api.save_session_cookies(s)
        ss.save_job_state({"kakao": None})
        ss.flush_titles()
        kavita_yaml.flush_all()
    _notify_expired_accounts(cfg, dead, log=log)

    # 쿠키 만료 알림은 만료가 처음 감지됐을 때 1번만 보내고, 정상으로 돌아오면
    # 다음 만료 때 다시 1번 보낸다(매 사이클마다 반복 알림 방지)
    already = bool(ss.load_job_state().get("kakao_cookie_expired_notified"))
    ss.save_job_state({"kakao_cookie_expired_notified": bool(total["auth_expired"])})
    if total["auth_expired"] and not already:
        discord_notify.notify(cfg, "🍪 카카오페이지 쿠키 만료",
                              "카카오페이지 로그인 쿠키가 만료된 것으로 보입니다. "
                              "플러그인 설정에서 쿠키를 새로 넣어주세요.",
                              color=discord_notify.COLOR_WARN)
    failures = [f for f in total["failures"] if not f.get("encrypted")]   # 암호화는 _notify_encrypted가 한 번만 알림
    if failures:
        discord_notify.notify_failures(cfg, failures)

    msg = "카카오페이지 완료: 신규 %d화 / 기다무 %d장 사용 / 실패 %d건%s%s" % (
        total["downloaded"], total["waitfree_used"], len(total["failures"]),
        (" / 쿠키 만료" if total["auth_expired"] else "")
        + (" / 암호화로 받을 수 없어 중단" if total["encrypted"] else ""),
        " (도중 취소됨)" if total["cancelled"] else "")
    log(msg)
    if manage_job:
        ss.save_job_state({"running": False, "finished_at": time.time(), "message": msg,
                            "stage": "cancelled" if total["cancelled"] else "done"})
    return total


def lookup_episodes(cfg, sid):
    """[선택 회차 다운로드] 탭용 회차 목록(받음/유료 표시 포함)."""
    t = ss.get_kakao_title(str(sid)) or {}
    session = build_session_from_cfg(cfg)
    if not t.get("title"):
        info = kakao_api.fetch_series_info(session, sid)
        t = dict(t, **_info_patch(info)) if info else t
    title = t.get("title") or str(sid)
    eps = kakao_api.fetch_episode_list(session, sid, series_title=title)
    on_disk = _existing_nos(downloader.title_dir(series_root(cfg, t), title, sid))
    received = ss.received_nos("kakao", sid)   # 받았다가 지우거나 옮긴 회차도 받은 것으로
    have = on_disk | received
    out = []
    for ep in eps:
        out.append({
            "no": ep["no"], "order": ep.get("order"), "subtitle": ep.get("subtitle", ""),
            "charge": not (ep.get("free") or ep.get("rented")),
            "rented": bool(ep.get("rented")), "downloaded": ep["no"] in have,
            "moved": ep["no"] in received and ep["no"] not in on_disk,
            "special": ep["no"] >= kakao_api.SPECIAL_EP_BASE,
        })
    return {"titleId": str(sid), "title": title, "platform": "kakao", "episodes": out}


def sync_purchased(cfg, log=print, manage_job=False):
    """카카오페이지 보관함 > 구매 목록의 작품을 자동으로 목록에 넣고, 구독 여부와 상관없이
    볼 수 있는 회차(구매·대여한 회차 + 무료 회차)를 받는다. 로그인 쿠키 필요."""
    res = {"series": 0, "added": 0, "downloaded": 0, "auth_expired": False}
    if not accounts(cfg):
        log("카카오 구매 작품 동기화: 로그인 쿠키가 없어 건너뜀")
        return res
    session = build_session_from_cfg(cfg)
    bought, seen, dead = [], set(), set()
    for n, cookie in accounts(cfg):  # 계정마다 구매 목록을 모은다 (같은 작품은 한 번)
        tag = log if n == 1 else _prefixed(log, n)
        try:
            s = session if n == 1 else account_session(cfg, n, cookie, log=log)
            if n == 1:
                kakao_api.refresh_token(s, log=log)
            for b in kakao_api.fetch_purchased_series(s, log=tag):
                if b["series_id"] not in seen:
                    seen.add(b["series_id"])
                    bought.append(b)
            if n > 1:
                kakao_api.save_session_cookies(s)
        except kakao_api.KakaoAuthExpired as e:
            tag("카카오 구매 작품 동기화: %s" % e)
            if n == 1:
                res["auth_expired"] = True
            else:
                dead.add(n)
        except Exception as e:  # noqa: BLE001
            tag("카카오 구매 목록 조회 실패: %s" % e)
    res["series"] = len(bought)
    log("카카오 구매 작품 %d개 확인" % len(bought))
    titles = ss.load_kakao_titles()
    from . import pipeline as _pl
    for i, b in enumerate(bought):
        if ss.load_job_state().get("cancel_requested"):
            break
        sid = b["series_id"]
        if sid not in titles:
            ok, msg, _sid = add_series(cfg, sid, log=log)
            if not ok:
                log("구매 작품 등록 건너뜀(%s): %s" % (b.get("title") or sid, msg))
                continue
            # 구매 작품은 자동 구독하지 않는다(구매 회차만 받으면 되므로) - 표시만
            ss.upsert_kakao_title({sid: {"subscribed": False, "purchased": True}})
            res["added"] += 1
        else:
            ss.upsert_kakao_title({sid: {"purchased": True}})
        t = ss.get_kakao_title(sid) or {}
        if _is_novel(t) and not novel_enabled(cfg):
            continue
        if _pl.bl_blocked(cfg, t):
            log("구매 작품 %s: %s" % (t.get("title", sid), _pl.genre_block_msg(cfg, t)))
            continue
        if manage_job:
            ss.save_job_state({"progress": i + 1, "total": len(bought),
                                "message": "카카오 구매 작품: %s" % t.get("title", sid)})
        r = download_series_all(cfg, session, sid, log=log, full=True, dead=dead,
                                cancel_check=lambda: ss.load_job_state().get("cancel_requested"))
        res["downloaded"] += r.get("downloaded", 0)
        if r.get("auth_expired"):
            res["auth_expired"] = True
            break
        if r.get("encrypted"):
            log("카카오 구매 작품: %s - 중단" % kakao_api.ENCRYPTED_MSG)
            break
    kakao_api.save_session_cookies(session)
    ss.save_job_state({"last_kakao_purchase_sync_at": time.time()})
    msg = "카카오 구매 작품 동기화 완료: 작품 %d개(새로 등록 %d) / 신규 %d화" % (
        res["series"], res["added"], res["downloaded"])
    log(msg)
    if manage_job:
        ss.save_job_state({"running": False, "stage": "done", "finished_at": time.time(), "message": msg})
    return res


def today_gift_due(cfg, now=None):
    """오늘의 선물을 오늘 아직 안 받았는지 (하루 1번, 날짜 기준)"""
    if not cfg.get("KAKAO_TODAY_GIFT", True) or not accounts(cfg):
        return False
    return ss.load_job_state().get("last_kakao_gift_day") != time.strftime("%Y-%m-%d", time.localtime(now))


def claim_today_gifts(cfg, log=print, dry_run=False):
    """카카오페이지 '오늘의 선물'(page.kakao.com/today-gift)에서 오늘 받을 수 있는 대여권을 계정마다 받는다.
    보통 목록 전체(하루 백여 작품, 수백 장)를 받을 수 있다. 혹시 장수가 모자랄 때를 위해 목록에 있는 작품
    (잠긴 회차가 남은 것 먼저)부터 받는다.
    받은 대여권(오늘의 선물 대여권, 기한 있음)은 '보유 대여권 자동 사용'이 켜져 있으면 다음 사이클에서 쓴다.
    dry_run이면 목록만 보여 주고 받지 않는다."""
    res = {"received": 0, "tracked": 0, "auth_expired": False}
    if not accounts(cfg):
        log("오늘의 선물: 로그인 쿠키가 없어 건너뜀")
        return res
    titles = ss.load_kakao_titles()
    now = time.time()
    session = build_session_from_cfg(cfg)
    for n, cookie in accounts(cfg):
        tag = log if n == 1 else _prefixed(log, n)
        try:
            s = session if n == 1 else account_session(cfg, n, cookie, log=log)
            if n == 1:
                kakao_api.refresh_token(s, log=log)
            result = kakao_api.fetch_today_gifts(s)
            left = int(result.get("num_receivable_ticket") or 0)
            items = kakao_api.today_gift_items(result)
            todo = [g for g in items if not g["received"]]

            def prio(g):
                t = titles.get(g["series_id"]) or {}
                return (0 if t and t.get("has_locked") else 1 if t else 2)
            todo.sort(key=prio)
            tag("오늘의 선물: 작품 %d개, 아직 안 받은 것 %d개, 오늘 더 받을 수 있는 대여권 %d장" % (
                len(items), len(todo), left))
            if not items and result:
                tag("오늘의 선물 응답(확인용): %s" % json.dumps(result, ensure_ascii=False)[:400])
            if dry_run:
                for g in todo[:30]:
                    tag("  %s%s (%d장)" % (g["title"] or g["series_id"],
                                           " [목록에 있음]" if g["series_id"] in titles else "", g["count"]))
                continue
            got, fails = 0, 0
            for g in todo:
                if left <= 0 or fails >= 5:
                    break
                code, msg = kakao_api.receive_today_gift(s, g["uid"], g["series_id"], helix=g["helix"])
                if code == 0:
                    got += 1
                    left -= g["count"]
                    res["received"] += g["count"]
                    if g["series_id"] in titles:
                        res["tracked"] += 1
                        ss.upsert_kakao_title({g["series_id"]: {"gift_at": now}})
                    tag("오늘의 선물 받음: %s (%d장)" % (g["title"] or g["series_id"], g["count"]))
                elif code == kakao_api.GIFT_ALREADY_RECEIVED:
                    continue
                elif code == kakao_api.GIFT_NOT_TARGET:
                    tag("오늘의 선물: 받을 수 없는 계정 - %s" % msg.strip())
                    break
                else:
                    fails += 1
                    tag("오늘의 선물 받기 실패: %s - %s %s" % (g["title"] or g["series_id"], code, msg.strip()))
                time.sleep(0.5)
            tag("오늘의 선물: %d개 작품에서 받음" % got)
            if n > 1:
                kakao_api.save_session_cookies(s)
        except kakao_api.KakaoAuthExpired as e:
            tag("오늘의 선물: %s" % e)
            if n == 1:
                res["auth_expired"] = True
        except Exception as e:  # noqa: BLE001
            tag("오늘의 선물 실패: %s" % e)
    if not dry_run:
        kakao_api.save_session_cookies(session)
        ss.save_job_state({"last_kakao_gift_day": time.strftime("%Y-%m-%d")})
        if res["received"] and not cfg.get("KAKAO_USE_OWNED_TICKETS"):
            log("오늘의 선물: 받은 대여권을 자동으로 쓰려면 설정에서 '보유 대여권 자동 사용'을 켜세요")
    return res


def run_kakao_series_job(cfg, sid, log=print, only_nos=None, force=False):
    """작품 하나 '지금 다운로드'(title_job 상태 사용). 미보유 회차 전부 시도."""
    t = ss.get_kakao_title(sid) or {}
    n_acc = len(accounts(cfg))
    log("카카오 다운로드 시작: %s (series_id=%s) / 저장 경로 %s / 로그인 쿠키 %s" % (
        t.get("title", sid), sid, series_root(cfg, t),
        ("계정 %d개" % n_acc if n_acc > 1 else "있음") if n_acc else "없음(무료 회차만)"))
    session = build_session_from_cfg(cfg)
    try:
        kakao_api.refresh_token(session, log=log)
    except kakao_api.KakaoAuthExpired as e:
        log("카카오페이지: %s" % e)

    label = platform_label(t, with_kind=True)

    def _progress(i, n, text):
        ss.save_title_job_state({"progress": i, "total": n,
                                  "message": "%s %s 받는 중 (%d/%d화)" % (label, text, i + 1, n)})

    try:
        r = download_series_all(cfg, session, sid, log=log, full=True, manual=True,
                                cancel_check=lambda: ss.load_title_job_state().get("cancel_requested"),
                                on_progress=_progress, only_nos=only_nos, force=force)
    finally:
        kakao_api.save_session_cookies(session)
    msg = "카카오 %s: 신규 %d화 / 볼 수 없는 회차 %d / 실패 %d%s" % (
        t.get("title", sid), r["downloaded"], r["locked"], len(r["failures"]),
        " / 쿠키 만료" if r["auth_expired"] else "")
    if r["failures"]:
        msg += " - 첫 실패: %s" % (r["failures"][0].get("error") or "")[:150]
    if not r["downloaded"] and not r["failures"] and not r["locked"]:
        cur = ss.get_kakao_title(sid) or {}
        if cur.get("last_result"):
            msg += " (%s)" % cur["last_result"]
    log(msg)
    ss.save_title_job_state({"running": False, "finished_at": time.time(), "message": msg,
                              "last_error": "쿠키 만료" if r["auth_expired"] else None})
    return r
