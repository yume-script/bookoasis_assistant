/* web/shell.js - 두 화면 공용 화면 틀 (YMPlayer와 같은 구성)
 *
 *  ┌ 위쪽 바: 메뉴 버튼(좁은 화면) · 로고+이름+버전 배지 · 지금 위치(모듈 › 메뉴)
 *  ├ 사이드바: 모듈마다 접고 펴는 그룹(아코디언), 그 안에 각 화면의 탭이 서브 메뉴로 · 맨 아래 [테마]와 계정
 *  └ 본문: 남은 화면 전체
 * 화면 스크립트(script.js, webtoon/script.js)는 그대로 두고, 원래 탭 막대는 숨긴 채 메뉴가 그 탭 버튼을 눌러 준다.
 * 다른 모듈의 서브 메뉴는 그 화면으로 이동하며 주소의 #탭 이름으로 해당 탭을 연다.
 * 테마/강조색은 YMPlayer와 같은 값(<html data-theme data-accent>)이고 이 브라우저에 기억한다.
 */
(function () {
  'use strict';
  var ICONS = {
    'cloud-arrow-down': '<path d="M12 13v8"/><path d="m8 17 4 4 4-4"/><path d="M20.9 18.1A5 5 0 0 0 18 9h-1.3A8 8 0 1 0 3 16.3"/>',
    'tv-play': '<path d="M2.5 17a24.12 24.12 0 0 1 0-10 2 2 0 0 1 1.4-1.4 49.56 49.56 0 0 1 16.2 0A2 2 0 0 1 21.5 7a24.12 24.12 0 0 1 0 10 2 2 0 0 1-1.4 1.4 49.55 49.55 0 0 1-16.2 0A2 2 0 0 1 2.5 17"/><path d="m10 15 5-3-5-3z"/>',
    'hand-pointer': '<path d="M22 14a8 8 0 0 1-8 8"/><path d="M18 11v-1a2 2 0 0 0-4 0"/><path d="M14 10V9a2 2 0 0 0-4 0v1"/><path d="M10 9.5V4a2 2 0 0 0-4 0v10"/><path d="M18 11a2 2 0 1 1 4 0v3a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-6-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"/>',
    'list-check': '<path d="m3 17 2 2 4-4"/><path d="m3 7 2 2 4-4"/><path d="M13 6h8"/><path d="M13 12h8"/><path d="M13 18h8"/>',
    'sliders': '<path d="M21 4h-7"/><path d="M10 4H3"/><path d="M21 12h-9"/><path d="M8 12H3"/><path d="M21 20h-5"/><path d="M12 20H3"/><path d="M14 2v4"/><path d="M8 10v4"/><path d="M16 18v4"/>',
    'calendar-days': '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4"/><path d="M8 2v4"/><path d="M3 10h18"/>',
    'terminal': '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/>',
    'book-open-reader': '<path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/>',
    'table-cells': '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/>',
    'bookmark': '<path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" fill="currentColor"/>',
    'bookmark-o': '<path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>',
    'ban': '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
    'clone': '<rect x="8" y="8" width="14" height="14" rx="2"/><path d="M4 16a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2"/>',
    'download': '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>',
    'user-pen': '<circle cx="10" cy="7" r="4"/><path d="M4 21v-2a4 4 0 0 1 4-4h4"/><path d="M18.4 12.6a2 2 0 1 1 2.8 2.8L16 20.6l-3.6.9.9-3.6z"/>',
    'clock-rotate-left': '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
    'film': '<rect x="2" y="3" width="20" height="18" rx="2"/><path d="M7 3v18"/><path d="M17 3v18"/><path d="M2 8h5"/><path d="M2 16h5"/><path d="M17 8h5"/><path d="M17 16h5"/>',
    'cube': '<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>',
    'chart-column': '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M8 17v-4"/><path d="M13 17V8"/><path d="M18 17v-7"/>',
    'gear': '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    'users': '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    'image': '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21"/>',
    'comment': '<path d="M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-6.4A8 8 0 1 1 21 12z"/>',
    'circle-question': '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
    'angles-left': '<path d="m11 17-5-5 5-5"/><path d="m18 17-5-5 5-5"/>',
    'bars': '<path d="M4 6h16"/><path d="M4 12h16"/><path d="M4 18h16"/>',
    'gamepad': '<path d="M6 11h4"/><path d="M8 9v4"/><path d="M15 12h.01"/><path d="M18 10h.01"/><path d="M17.3 5H6.7a4 4 0 0 0-3.98 3.59l-.6 5.98A3 3 0 0 0 5.1 18c1 0 1.96-.5 2.5-1.34L8.7 15h6.6l1.1 1.66A3 3 0 0 0 18.9 18a3 3 0 0 0 2.98-3.43l-.6-5.98A4 4 0 0 0 17.3 5z"/>',
    'xmark': '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    'check': '<path d="M20 6 9 17l-5-5"/>',
    'key': '<circle cx="7.5" cy="15.5" r="4.5"/><path d="m10.7 12.3 9.8-9.8"/><path d="m16 7 3 3"/><path d="m18 5 2 2"/>',
    'right-from-bracket': '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
    'trash': '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
    'chevron-down': '<path d="m6 9 6 6 6-6"/>',
    'cloud-arrow-up': '<path d="M4 14.9A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 2.5 8.2"/><path d="M12 12v9"/><path d="m16 16-4-4-4 4"/>',
    'paper-plane': '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
    'chevron-up': '<path d="m18 15-6-6-6 6"/>',
    'book-down': '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/><path d="M12 7v7"/><path d="m9 11 3 3 3-3"/>',
    'link': '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    'heart': '<path d="M19 14c1.5-1.5 3-3.2 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.8 0-3 .5-4.5 2-1.5-1.5-2.7-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4 3 5.5l7 7z"/>',
    'cubes': '<path d="M12 2 3 7v10l9 5 9-5V7z"/><path d="m3 7 9 5 9-5"/><path d="M12 12v10"/>',
    'palette': '<circle cx="13.5" cy="6.5" r="1.2" fill="currentColor"/><circle cx="17.5" cy="10.5" r="1.2" fill="currentColor"/><circle cx="8.5" cy="7.5" r="1.2" fill="currentColor"/><circle cx="6.5" cy="12.5" r="1.2" fill="currentColor"/><path d="M12 2a10 10 0 0 0 0 20 2 2 0 0 0 2-2c0-.5-.2-1-.5-1.3-.3-.4-.5-.8-.5-1.3a2 2 0 0 1 2-2h2.4A5.6 5.6 0 0 0 22 9.8C22 5.5 17.5 2 12 2z"/>'
  };
  var MENU = [
    { id: 'wtm', title: '웹툰 다운로더', icon: 'book-open-reader', href: 'webtoon', tabsSel: '.wtm-tabs',
      items: [
        { tab: 'all', label: '전체목록', icon: 'table-cells' },
        { tab: 'subscribed', label: '구독중', icon: 'bookmark' },
        { tab: 'unsubscribed', label: '구독해제', icon: 'bookmark-o' },
        { tab: 'excluded', label: '제외됨', icon: 'ban' },
        { tab: 'duplicate', label: '중복', icon: 'clone' },
        { tab: 'manual', label: '선택 회차 다운로드', icon: 'download' },
        { tab: 'authors', label: '작가·태그 관리', icon: 'user-pen' },
        { tab: 'history', label: '다운로드 이력', icon: 'clock-rotate-left' },
        { tab: 'hourly', label: '시간대별 다운로드', icon: 'chart-column' },
        { tab: 'settings', label: '설정', icon: 'gear' },
        { tab: 'help', label: '도움말', icon: 'circle-question' }
      ] },
    { id: 'gdw', title: '드라이브 변경 감시', icon: 'cloud-arrow-down', href: 'watch', tabsSel: '.gdw-tabs',
      items: [
        { tab: 'events', label: '변경 기록', icon: 'list-check' },
        { tab: 'setup', label: '감시 설정', icon: 'sliders' },
        { tab: 'schedule', label: '스캔 일정', icon: 'calendar-days' },
        { tab: 'log', label: '로그', icon: 'terminal' }
      ] },
    // Plex rclone 변경 감시: 드라이브 변경 감시 화면(watch)의 Plex 설정 탭을 따로 떼어 낸 메뉴 (page: 같은 화면을 쓰는 모듈).
    // 설정 > 메뉴의 [사이드 메뉴에 보이기]로 끌 수 있다 - 감시 화면 위쪽 탭 막대의 [Plex 설정]으로도 간다
    { id: 'gdwplex', page: 'gdw', title: 'Plex rclone 변경 감시', icon: 'film', href: 'watch', tabsSel: '.gdw-tabs',
      items: [
        { tab: 'plex', label: 'Plex 설정', icon: 'film' }  // Plex 스캔을 켜고 끄는 것도 이 화면에서 (GDWPLX_ENABLED)
      ] },
    // 미니게임: 게임 목록은 서버(/api/modules의 games)에서 받아 채운다. 탭 막대 대신 주소의 #게임id로 고른다
    { id: 'mini', title: '미니게임', icon: 'gamepad', href: 'games', hashNav: true, items: [] },
    // 텔레그램 자동 올리기: 따로 설치하는 프로그램(tgup). .env의 TGUP_URL이 있을 때만 보이고 그 주소를 새 탭으로 연다
    { id: 'tgup', title: '텔레그램 자동 올리기', icon: 'cloud-arrow-up', href: 'tgup', hashNav: true,
      items: [
        { tab: 'status', label: '진행 상태 (새 탭)', icon: 'list-check' },
        { tab: 'send', label: '파일 골라 보내기 (새 탭)', icon: 'hand-pointer' },
        { tab: 'youtube', label: '유튜브 보내기 (새 탭)', icon: 'tv-play' },
        { tab: 'copy', label: '채널 복사 (새 탭)', icon: 'clone' },
        { tab: 'rules', label: '규칙 (새 탭)', icon: 'sliders' },
        { tab: 'account', label: '텔레그램 계정 (새 탭)', icon: 'paper-plane' }
      ] },
    // 브런치 EPUB 받기 (brunch.co.kr 브런치북·글 -> EPUB)
    { id: 'brunch', title: '브런치 EPUB', icon: 'book-down', href: 'brunch', tabsSel: '.brunch-tabs',
      items: [
        { tab: 'browse', label: '연재 목록', icon: 'table-cells' },
        { tab: 'url', label: '주소로 받기', icon: 'link' },
        { tab: 'history', label: '받은 목록', icon: 'clock-rotate-left' },
        { tab: 'settings', label: '설정', icon: 'gear' }
      ] },
    // BookOasis 3D 서재: 따로 설치하는 프로그램(bookoasis_3d). .env의 LIB3D_URL이 있을 때만 보이고 그 주소를 새 탭으로 연다
    { id: 'lib3d', title: 'BookOasis 3D 서재', icon: 'cube', href: 'library3d', hashNav: true,
      items: [{ tab: 'hall', label: '둘러보기 (새 탭)', icon: 'cube' }, { tab: 'settings', label: '서재 설정 (새 탭)', icon: 'gear' }] },
    // 설정: 예전의 설정 창을 화면(settings.html)으로 - 늘 보인다 (숨길 수 없음)
    { id: 'settings', title: '설정', icon: 'gear', href: 'settings', tabsSel: '.settings-tabs', always: true,
      items: [
        { tab: 'view', label: '화면', icon: 'palette' },
        { tab: 'menu', label: '메뉴', icon: 'bars' },
        { tab: 'users', label: '사용자', icon: 'users' },
        { tab: 'mcp', label: 'MCP', icon: 'robot' },
        { tab: 'thanks', label: 'Thanks to', icon: 'heart' },
        { tab: 'about', label: '정보', icon: 'circle-info' }
      ] }
  ];
  var THEMES = [
    { id: 'dark', label: '다크', colors: ['#141517', '#1d1f22', '#ececec'] },
    { id: 'light', label: '라이트', colors: ['#f3f4f6', '#ffffff', '#1c1e22'] },
    { id: 'black', label: '블랙 (OLED)', colors: ['#000000', '#0d0e10', '#ececec'] },
    { id: 'navy', label: '네이비', colors: ['#0f1623', '#172030', '#e6ebf3'] },
    { id: 'auto', label: '시스템 따라', colors: ['#141517', '#f3f4f6', '#888888'] }
  ];
  var ACCENTS = [
    { id: 'amber', label: '주황 (기본)', color: '#e5a00d' }, { id: 'blue', label: '파랑', color: '#3b82f6' },
    { id: 'green', label: '초록', color: '#22c55e' }, { id: 'purple', label: '보라', color: '#a855f7' },
    { id: 'red', label: '빨강', color: '#ef4444' }, { id: 'pink', label: '분홍', color: '#ec4899' },
    { id: 'teal', label: '청록', color: '#14b8a6' }
  ];
  var THEME_KEY = 'bo_theme', OPEN_KEY = 'bo_nav_open', NAV_KEY = 'bo_nav_order';
  // 사이드 메뉴에 기본으로 안 보이는 묶음 (설정 > 메뉴의 [사이드 메뉴에 보이기]로 켬). .env MENU_HIDDEN(기본 brunch)도 같은 뜻
  var DEFAULT_HIDDEN = [];
  function pageOf(m) { return m.page || m.id; }   // 그 묶음이 쓰는 화면(모듈) - Plex 스캔은 드라이브 변경 감시 화면
  var root = document.documentElement;
  var current = document.body.getAttribute('data-module');
  function onPage(m) { return pageOf(m) === current; }
  var mod = MENU.filter(function (m) { return m.id === current; })[0];

  function storeGet(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function storeSet(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* 저장소를 못 쓰는 브라우저 */ } }
  function h(tag, attrs, children) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (attrs[k] == null) return;  // null이면 속성을 두지 않는다 (disabled: 조건 ? 'disabled' : null)
      if (k === 'text') n.textContent = attrs[k];
      else if (k === 'class') n.className = attrs[k];
      else if (k.slice(0, 2) === 'on') n.addEventListener(k.slice(2), attrs[k]);
      else n.setAttribute(k, attrs[k]);
    });
    (children || []).forEach(function (c) { if (c) n.appendChild(c); });
    return n;
  }
  function icon(name, cls) {
    var span = document.createElement('span');
    span.className = cls || 'app-icon';
    span.setAttribute('aria-hidden', 'true');
    span.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
      'stroke-linejoin="round">' + (ICONS[name] || '') + '</svg>';  // ICONS는 위의 고정 문자열
    return span;
  }

  // ── 테마 (YMPlayer theme.js와 같은 구조) ──
  // 기본 테마는 서버(설정 > 화면, ui_prefs.json)에 두고 모든 브라우저가 따른다. 이 브라우저에서 따로 고른 테마(bo_theme)가 있으면 그게 우선.
  // 다음에 열 때 깜빡이지 않게 서버 기본값도 브라우저(bo_theme_default)에 적어 두고, 각 화면 머리의 짧은 스크립트가 먼저 읽는다.
  var DEFAULT_KEY = 'bo_theme_default';
  function readJSON(key) { try { return JSON.parse(storeGet(key) || 'null') || {}; } catch (e) { return {}; } }
  var defaults = { theme: readJSON(DEFAULT_KEY).theme || 'dark', accent: readJSON(DEFAULT_KEY).accent || 'amber' };
  var mine = { theme: readJSON(THEME_KEY).theme || '', accent: readJSON(THEME_KEY).accent || '' };
  function applyTheme() {
    root.setAttribute('data-theme', mine.theme || defaults.theme);
    root.setAttribute('data-accent', mine.accent || defaults.accent);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = getComputedStyle(root).getPropertyValue('--bg').trim() || '#141517';
    setFavicon();
  }
  function saveMine() {
    storeSet(THEME_KEY, JSON.stringify(mine.theme || mine.accent ? mine : {}));
    applyTheme();
  }
  function setDefaults(d) {
    if (d && d.theme) defaults.theme = d.theme;
    if (d && d.accent) defaults.accent = d.accent;
    storeSet(DEFAULT_KEY, JSON.stringify(defaults));
    applyTheme();
  }

  // ── 로고 / 파비콘: 초승달 + 'P'. 로고는 강조색을 따르고, 파비콘은 이 앱의 고유색(보라)으로 고정해 다른 앱 탭과 구분한다 ──
  var LOGO_INNER = '<rect class="logo-bg" width="64" height="64" rx="15"/>' +
    '<circle class="logo-ink" cx="23" cy="37" r="17"/><circle class="logo-bg" cx="33" cy="29" r="14.5"/>' +
    '<path class="logo-ink" style="stroke:var(--accent);stroke-width:7;stroke-linejoin:round;paint-order:stroke" d="M52.2 22.7Q52.2 25 51.1 26.7Q50.1 28.5 48.2 29.5Q46.3 30.5 43.6 30.5H37.8V38.7H32.9V15.3H43.4Q47.6 15.3 49.9 17.2Q52.2 19.2 52.2 22.7ZM47.2 22.8Q47.2 19.1 42.9 19.1H37.8V26.7H43Q45.1 26.7 46.2 25.7Q47.2 24.7 47.2 22.8Z"/>';
  var BRAND_HTML = '<i>B</i>ook<i>O</i>asis<i>A</i>ssistant';
  var FAVICON_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="15" fill="#8b3fd9"/><circle cx="23" cy="37" r="17" fill="#fff"/><circle cx="33" cy="29" r="14.5" fill="#8b3fd9"/><path d="M52.2 22.7Q52.2 25 51.1 26.7Q50.1 28.5 48.2 29.5Q46.3 30.5 43.6 30.5H37.8V38.7H32.9V15.3H43.4Q47.6 15.3 49.9 17.2Q52.2 19.2 52.2 22.7ZM47.2 22.8Q47.2 19.1 42.9 19.1H37.8V26.7H43Q45.1 26.7 46.2 25.7Q47.2 24.7 47.2 22.8Z" fill="#fff" stroke="#8b3fd9" stroke-width="7" stroke-linejoin="round" paint-order="stroke"/></svg>';
  function setFavicon() {
    var link = document.querySelector('link[rel="icon"]');
    if (!link) { link = document.createElement('link'); link.rel = 'icon'; document.head.appendChild(link); }
    link.type = 'image/svg+xml';
    link.href = 'data:image/svg+xml,' + encodeURIComponent(FAVICON_SVG);
  }
  applyTheme();

  // 로그인 화면: 테마·파비콘·로고만 쓰고 화면 틀(메뉴)은 만들지 않는다
  if (document.body.classList.contains('login-body')) {
    var loginMark = document.querySelector('.login-brand .brand-mark');
    if (loginMark) loginMark.innerHTML = '<svg class="logo" viewBox="0 0 64 64" aria-hidden="true">' + LOGO_INNER + '</svg>';
    var loginName = document.querySelector('.login-brand .brand-name');
    if (loginName) loginName.innerHTML = BRAND_HTML;
    window.GdwShell = { setDefaults: setDefaults };
    return;
  }

  // 로그인이 풀리면(만료, 비밀번호 변경, 계정 삭제) API가 401을 주므로 로그인 화면으로. 로그인 뒤 지금 화면으로 돌아온다
  if (window.fetch) {
    var rawFetch = window.fetch.bind(window);
    window.fetch = function () {
      return rawFetch.apply(null, arguments).then(function (res) {
        if (res.status === 401) {
          var page = location.pathname.split('/').filter(Boolean)[0] || '';
          location.href = 'login#' + encodeURIComponent(page + location.hash);
        }
        return res;
      });
    };
  }
  function api(path, body) {  // 설정 창의 계정 요청: 실패면 서버의 오류 문구로 reject
    return fetch(path, body === undefined ? { credentials: 'same-origin' } : { method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (!r.ok || d.success === false) throw new Error(d.error || 'HTTP ' + r.status);
          return d;
        });
      });
  }
  function toast(msg, kind) {
    var t = h('div', { class: 'shell-toast' + (kind ? ' ' + kind : ''), role: 'status', text: msg });
    document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, 3000);
  }

  // ── 창 (YMPlayer util.js modal과 같은 모양) ──
  function modal(title, body, actions) {
    var wrap;
    function close() { if (wrap) wrap.remove(); document.removeEventListener('keydown', onKey); }
    function onKey(ev) { if (ev.key === 'Escape') close(); }
    wrap = h('div', { class: 'modal', onclick: function (e) { if (e.target === wrap) close(); } }, [
      h('div', { class: 'modal-card', role: 'dialog', 'aria-label': title }, [
        h('div', { class: 'modal-head' }, [h('h3', { text: title }),
          h('button', { type: 'button', class: 'icon-btn', title: '닫기', 'aria-label': '닫기', onclick: function () { close(); } }, [icon('xmark')])]),
        h('div', { class: 'modal-body' }, [body]),
        actions && actions.length ? h('div', { class: 'modal-foot' }, actions) : null])]);
    document.body.appendChild(wrap);
    document.addEventListener('keydown', onKey);
    return { el: wrap, close: close };
  }
  function swatch(t) {
    var sw = h('div', { class: 'sw' });
    t.colors.forEach(function (c) { var i = document.createElement('i'); i.style.background = c; sw.appendChild(i); });
    return sw;
  }
  /** 테마 고르기 (YMPlayer themePicker). admin이면 서버 기본값을 고른다. */
  function themePicker(admin) {
    var cur = admin ? { theme: defaults.theme, accent: defaults.accent } : { theme: mine.theme, accent: mine.accent };
    var box = h('div', { class: 'theme-pick' });
    function pick(key, id) {
      cur[key] = id;
      if (admin) {
        fetch('api/ui-prefs', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(cur) }).then(function (r) { return r.json(); }).then(function (d) { if (d.ui) setDefaults(d.ui); draw(); });
      } else { mine = { theme: cur.theme, accent: cur.accent }; saveMine(); }
      draw();
    }
    function draw() {
      var shownTheme = cur.theme || defaults.theme, shownAccent = cur.accent || defaults.accent;
      while (box.firstChild) box.removeChild(box.firstChild);
      var grid = h('div', { class: 'theme-grid' });
      THEMES.forEach(function (t) {
        grid.appendChild(h('button', { type: 'button', class: 'theme-opt' + (shownTheme === t.id ? ' on' : ''),
          onclick: function () { pick('theme', t.id); } }, [swatch(t), h('span', { text: t.label })]));
      });
      var row = h('div', { class: 'accent-row' });
      ACCENTS.forEach(function (a) {
        var b = h('button', { type: 'button', class: 'accent-opt' + (shownAccent === a.id ? ' on' : ''), title: a.label, 'aria-label': a.label,
          onclick: function () { pick('accent', a.id); } }, [shownAccent === a.id ? icon('check') : null]);
        b.style.background = a.color;
        row.appendChild(b);
      });
      box.appendChild(h('div', {}, [h('h4', { text: admin ? '기본 테마 (모든 브라우저)' : '테마' }), grid]));
      box.appendChild(h('div', {}, [h('h4', { text: '강조색' }), row]));
      if (!admin) {
        var cb = h('input', { type: 'checkbox' });
        cb.checked = !cur.theme && !cur.accent;
        cb.addEventListener('change', function () {
          if (cb.checked) { cur.theme = ''; cur.accent = ''; mine = { theme: '', accent: '' }; saveMine(); draw(); }
        });
        box.appendChild(h('label', { class: 'theme-default' }, [cb, document.createTextNode('설정의 기본 테마 쓰기')]));
      }
    }
    draw();
    return box;
  }
  function openThemeDialog() {
    var m = modal('테마', themePicker(false), [h('button', { type: 'button', class: 'btn btn-accent', text: '닫기', onclick: function () { m.close(); } })]);
  }
  /** 설정 (YMPlayer 설정의 탭 구성 중 이 프로그램에 맞는 것: 화면 / 정보) */
  /** 설정의 화면들 (설정 화면 settings.html의 탭) - [id, 이름, 만들기] */
  function settingsPages() {
    return [
      ['view', '화면', function () {
        return h('div', {}, [h('p', { class: 'muted', text: '모든 브라우저의 기본 테마입니다. 브라우저마다 따로 고르려면 왼쪽 아래 계정 옆의 팔레트 버튼을 쓰세요.' }),
          themePicker(true)]);
      }],
      ['menu', '메뉴', navPane],
      ['users', '사용자', usersPane],
      ['mcp', 'MCP', mcpPane],
      ['thanks', 'Thanks to', thanksPane],
      ['about', '정보', function () {
        var list = h('div', { class: 'about-list' });
        var names = { wtm: '웹툰 다운로더', gdw: '드라이브 변경 감시', tgup: '텔레그램 자동 올리기', brunch: '브런치 EPUB', mini: '미니게임' };
        Object.keys(names).forEach(function (k) {
          list.appendChild(h('div', { class: 'about-row' }, [h('span', { text: names[k] }),
            h('b', { text: (info.versions && info.versions[k] ? 'v' + info.versions[k] : '-') +
              (k === 'gdw' && info.windows ? ' (윈도우에서는 사용 불가)' : (info[k] === false ? ' (꺼짐)' : '')) })]));
        });
        list.appendChild(h('div', { class: 'about-row' }, [h('span', { text: '프로그램' }), h('b', { text: info.version ? 'v' + info.version : '-' })]));
        var up = info.update || {};
        list.appendChild(h('div', { class: 'about-row' }, [h('span', { text: '최신 버전 (GitHub)' }),
          h('b', { text: up.latest ? ('v' + up.latest + (up.available ? ' · 업데이트 있음' : ' · 최신')) :
            (up.error ? '확인 실패' : '확인 중') })]));
        return h('div', {}, [list, updatePane(), h('p', { class: 'muted', text: '모듈 켜기/끄기와 경로·토큰 같은 실행 환경은 .env에서 바꿉니다 (WTM_ENABLED / GDW_ENABLED / MINI_ENABLED). ' +
          '드라이브 변경 감시는 리눅스 전용이라 윈도우에서는 사용할 수 없습니다.' })]);
      }]
    ];
  }
  /** 설정 화면(settings.html): 탭을 누르면 그 내용을 아래에 그린다 (예전 설정 창의 내용 그대로 - 창 대신 화면) */
  function mountSettingsPage() {
    var bar = document.querySelector('.settings-tabs'), pane = document.getElementById('settings-pane');
    if (!bar || !pane) return null;
    var pages = {};
    settingsPages().forEach(function (p) { pages[p[0]] = p[2]; });
    function show(tab) {
      if (!pages[tab]) tab = 'view';
      bar.querySelectorAll('[data-tab]').forEach(function (b) {
        var on = b.getAttribute('data-tab') === tab;
        b.classList.toggle('is-on', on);
        b.setAttribute('aria-selected', String(on));
      });
      while (pane.firstChild) pane.removeChild(pane.firstChild);
      pane.appendChild(pages[tab]());
    }
    bar.addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-tab]');
      if (b) show(b.getAttribute('data-tab'));
    });
    var first = decodeURIComponent((location.hash || '').slice(1));
    show(pages[first] ? first : 'view');
    return { redraw: function () { var on = bar.querySelector('.is-on'); show(on ? on.getAttribute('data-tab') : 'view'); } };
  }
  var info = {};

  /** 설정 > 정보 > 업데이트: 받을 커밋 보기 · 지금 업데이트 · 이전 버전으로 (gdw/updater.py - git pull + 점검 + 다시 시작) */
  function updatePane() {
    var box = h('div', { class: 'update-box' }, [h('h4', { text: '업데이트' }), h('p', { class: 'muted', text: '확인 중...' })]);
    var timer = null, wasRunning = false;
    function stop() { if (timer) { clearTimeout(timer); timer = null; } }
    function btn(text, cls, fn) { return h('button', { type: 'button', class: 'btn' + (cls ? ' ' + cls : ''), text: text, onclick: fn }); }
    function waitBack(from) {   // 다시 시작하는 동안 서버가 잠깐 끊긴다 - 돌아오면 새로고침
      var t0 = Date.now(), sawDown = false;
      if (box.dataset.waiting) return;
      box.dataset.waiting = '1';
      (function poll() {
        if (!document.body.contains(box)) return;
        fetch('api/modules', { credentials: 'same-origin' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (m) {
          if (m && m.version && m.version !== from) { toast('v' + m.version + '(으)로 다시 시작했습니다.', 'success'); setTimeout(function () { location.reload(); }, 800); return; }
          if (m && sawDown) { location.reload(); return; }
          if (!m) sawDown = true;
          if (Date.now() - t0 > 240000) { toast('다시 시작을 기다리다 멈췄습니다 - 서비스 상태를 확인하세요.', 'error'); return; }
          setTimeout(poll, 3000);
        }, function () { sawDown = true; setTimeout(poll, 3000); });
      })();
    }
    function draw(st) {
      while (box.firstChild) box.removeChild(box.firstChild);
      box.appendChild(h('h4', { text: '업데이트' }));
      if (st.blocked) {
        box.appendChild(h('p', { class: 'muted', text: st.blocked }));
        box.appendChild(h('p', { class: 'muted', text: '직접 하려면: cd /opt/bookoasis_assistant && git pull && systemctl restart bookoasis_assistant' }));
        return;
      }
      var list = h('div', { class: 'about-list' });
      list.appendChild(h('div', { class: 'about-row' }, [h('span', { text: '지금 코드' }), h('b', { text: (st.branch || '') + ' @ ' + (st.current || '') })]));
      var behind = st.behind || [];
      list.appendChild(h('div', { class: 'about-row' }, [h('span', { text: '받을 변경' }),
        h('b', { text: st.fetch_error ? 'GitHub 확인 실패' : behind.length ? behind.length + '개' : '없음 (최신)' })]));
      if (st.last && st.last.at) {
        list.appendChild(h('div', { class: 'about-row' }, [h('span', { text: '마지막 화면 업데이트' }),
          h('b', { text: new Date(st.last.at * 1000).toLocaleString() + ' · ' + (st.last.result === 'ok' ? (st.last.from ? 'v' + st.last.from + ' → v' + st.last.to : '완료') : (st.last.result || '')) })]));
      }
      box.appendChild(list);
      if (st.fetch_error) box.appendChild(h('p', { class: 'muted', text: st.fetch_error }));
      if (behind.length) {
        var ul = h('ul', { class: 'update-commits' });
        behind.slice(0, 15).forEach(function (c) { ul.appendChild(h('li', {}, [h('code', { text: c.sha }), document.createTextNode(' ' + c.title)])); });
        if (behind.length > 15) ul.appendChild(h('li', { class: 'muted', text: '... 외 ' + (behind.length - 15) + '개' }));
        box.appendChild(ul);
      }
      if (st.dirty && st.dirty.length) box.appendChild(h('p', { class: 'muted', text: '직접 고친 파일이 있어 업데이트할 수 없습니다: ' + st.dirty.join(', ') }));
      if (st.ahead) box.appendChild(h('p', { class: 'muted', text: 'GitHub에 없는 커밋 ' + st.ahead + '개가 있습니다 - 빨리 감기(ff)가 안 되면 업데이트하지 않습니다.' }));
      if (st.busy && st.busy.length && !st.running) box.appendChild(h('p', { class: 'muted', text: '지금 하는 일 (업데이트하면 끊었다가 다시 시작 후 이어서 함): ' + st.busy.join(' · ') }));
      if (st.running || st.restart || (st.log && st.log.length)) {
        box.appendChild(h('pre', { class: 'update-log', text: (st.log || []).join('\n') || st.phase || '' }));
      }
      var actions = h('div', { class: 'user-add' });
      if (st.running || st.restart) {
        actions.appendChild(h('span', { class: 'muted', text: st.restart ? '다시 시작하는 중...' : '진행 중...' }));
      } else {
        actions.appendChild(btn('새 버전 확인', '', function () { load(true); }));
        if (behind.length && !(st.dirty && st.dirty.length)) {
          actions.appendChild(btn('지금 업데이트', 'btn-accent', function () {
            var msg = '변경 ' + behind.length + '개를 받아 적용하고 프로그램을 다시 시작합니다 (잠깐 화면이 끊김).';
            if (st.busy && st.busy.length) msg += '\n\n지금 하는 일이 끊깁니다:\n- ' + st.busy.join('\n- ');
            if (!window.confirm(msg + '\n\n계속할까요?')) return;
            start('update');
          }));
        }
        if (st.prev) {
          actions.appendChild(btn('이전 버전으로', '', function () {
            if (!window.confirm('바로 전 버전(' + (st.prev_title || st.prev.slice(0, 7)) + ')으로 되돌리고 다시 시작할까요?')) return;
            start('rollback');
          }));
        }
      }
      box.appendChild(actions);
      stop();
      wasRunning = !!(st.running || st.restart);
      if (st.restart) { waitBack(info.version); return; }
      if (st.running) timer = setTimeout(function () { load(false); }, 1500);
    }
    function start(action) {
      api('api/update', { action: action }).then(function () { load(false); }, function (e) { toast(e.message, 'error'); });
    }
    function load(fetchNew) {
      api('api/update' + (fetchNew ? '?fetch=1' : '')).then(draw, function (e) {
        if (wasRunning) { waitBack(info.version); return; }   // 다시 시작하느라 서버가 끊김
        draw({ blocked: e.message });
      });
    }
    load(true);
    return box;
  }

  /** 설정 > Thanks to (YMPlayer와 같은 구성): 고마운 분, 참고한 저장소, 쓰는 오픈소스, 변경 이력(날짜별, 새것이 위). 내용은 web/credits.json */
  function thanksPane() {
    var box = h('div', { class: 'thanks' }, [h('p', { class: 'muted', text: '불러오는 중...' })]);
    function link(it) {
      return h('li', { class: 'thanks-item' }, [
        h('div', { class: 'thanks-name' }, [it.url ? h('a', { href: it.url, target: '_blank', rel: 'noopener', text: it.name }) : h('b', { text: it.name }),
          it.url ? h('span', { class: 'thanks-url', text: it.url.replace(/^https?:\/\//, '') }) : null]),
        h('p', { class: 'thanks-note', text: it.note || '' })]);
    }
    function section(ic, title, kids) { return h('div', { class: 'thanks-card' }, [h('h4', {}, [icon(ic), document.createTextNode(' ' + title)])].concat(kids)); }
    api('credits.json').then(function (c) {
      while (box.firstChild) box.removeChild(box.firstChild);
      var repo = c.repo || '', byDate = [];
      (c.changelog || []).forEach(function (e) {
        var last = byDate[byDate.length - 1];
        if (last && last.date === e.date) last.items.push(e); else byDate.push({ date: e.date, items: [e] });
      });
      box.appendChild(section('heart', '특별히 고마운 분', (c.people || []).map(function (p) {
        return h('div', { class: 'thanks-item' }, [h('div', { class: 'thanks-name' }, [h('b', { text: p.name }), h('span', { class: 'thanks-url', text: p.role || '' })]),
          h('p', { class: 'thanks-note', text: p.note || '' })]);
      })));
      box.appendChild(section('link', '참고한 저장소', [h('p', { class: 'muted', text: 'BookOasis Assistant는 아래 프로젝트에서 출발했거나 아이디어를 얻었습니다. 고맙습니다.' }),
        h('ul', { class: 'thanks-list' }, (c.sources || []).map(link))]));
      box.appendChild(section('cubes', '쓰고 있는 오픈소스', [h('ul', { class: 'thanks-list' }, (c.libraries || []).map(link))]));
      box.appendChild(section('clock-rotate-left', '변경 이력', [
        repo ? h('p', { class: 'muted' }, [document.createTextNode('저장소: '), h('a', { href: repo, target: '_blank', rel: 'noopener', text: repo.replace(/^https?:\/\//, '') })]) : null
      ].concat(byDate.map(function (g) {
        return h('section', { class: 'changelog-day' }, [h('h5', { text: g.date }), h('ul', { class: 'changelog' }, g.items.map(function (e) {
          return h('li', {}, [repo ? h('a', { class: 'changelog-pr', href: repo + '/pull/' + e.pr, target: '_blank', rel: 'noopener', text: '#' + e.pr }) : null,
            h('span', {}, [e.version ? h('span', { class: 'changelog-ver', text: 'v' + e.version }) : null, document.createTextNode(e.title)])]);
        }))]);
      }))));
    }).catch(function (e) {
      while (box.firstChild) box.removeChild(box.firstChild);
      box.appendChild(h('p', { class: 'muted', text: '불러오지 못했습니다: ' + e.message }));
    });
    return box;
  }
  function openThanks() {   // 사이드바 아래 하트 버튼 - 설정 창을 못 여는 사용자도 볼 수 있게
    var m = modal('Thanks to', thanksPane(), [h('button', { type: 'button', class: 'btn btn-accent', text: '닫기', onclick: function () { m.close(); } })]);
  }

  /** 설정 > 메뉴: 사이드 메뉴의 모듈 순서와 각 모듈 안 메뉴 순서 (모든 브라우저 공통, ui_prefs.json) */
  function navPane() {
    var box = h('div', { class: 'nav-order' });
    function save() {
      storeSet(NAV_KEY, JSON.stringify(navOrder));
      applyNavOrder();
      api('api/ui-prefs', { nav: navOrder }).catch(function (e) { toast(e.message, 'error'); });
      draw();
    }
    function move(list, index, delta) {  // 지금 보이는 순서 전체를 저장해 둔다 (기본 순서가 바뀌어도 그대로)
      var j = index + delta;
      if (j < 0 || j >= list.length) return null;
      var copy = list.slice();
      var tmp = copy[index]; copy[index] = copy[j]; copy[j] = tmp;
      return copy;
    }
    function arrows(list, index, apply, label) {
      return h('span', { class: 'row-actions' }, [
        h('button', { type: 'button', class: 'icon-btn', title: label + ' 위로', 'aria-label': label + ' 위로', disabled: index === 0 ? 'disabled' : null,
          onclick: function () { var l = move(list, index, -1); if (l) { apply(l); save(); } } }, [icon('chevron-up')]),
        h('button', { type: 'button', class: 'icon-btn', title: label + ' 아래로', 'aria-label': label + ' 아래로', disabled: index === list.length - 1 ? 'disabled' : null,
          onclick: function () { var l = move(list, index, 1); if (l) { apply(l); save(); } } }, [icon('chevron-down')])]);
    }
    function draw() {
      while (box.firstChild) box.removeChild(box.firstChild);
      box.appendChild(h('p', { class: 'muted', text: '왼쪽 메뉴의 순서와 보이기입니다. 모든 브라우저에 똑같이 적용됩니다. 꺼진 모듈은 보이지 않습니다. ' +
        '[사이드 메뉴에 보이기]를 끈 묶음도 기능은 그대로입니다 (Plex rclone 변경 감시는 드라이브 변경 감시 화면의 [Plex 설정] 탭으로도 갑니다). 설정은 늘 보입니다.' }));
      var mods = orderedMenu().filter(function (m) { return info[pageOf(m)] !== false; });
      var groupIds = mods.map(function (m) { return m.id; });
      mods.forEach(function (m, gi) {
        var tabs = orderedItems(m).map(function (it) { return it.tab; });
        var showChk = h('input', { type: 'checkbox', 'aria-label': m.title + ' 사이드 메뉴에 보이기' });
        showChk.checked = shownInNav(m.id);
        if (m.always) showChk.disabled = true;   // (설정은 늘 보임)
        showChk.addEventListener('change', function () {
          navOrder.visible = Object.assign({}, navOrder.visible || {});
          navOrder.visible[m.id] = showChk.checked;
          applyVisibility();
          save();
        });
        var card = h('div', { class: 'nav-order-group' + (showChk.checked ? '' : ' nav-order-off') }, [
          h('div', { class: 'about-row nav-order-head' }, [h('b', { text: m.title }),
            h('span', { class: 'row-actions' }, [h('label', { class: 'nav-show', title: '사이드 메뉴에 보이기' }, [showChk, h('span', { text: '사이드 메뉴에 보이기' })]),
              arrows(groupIds, gi, function (l) { navOrder.groups = l; }, m.title)])])]);
        orderedItems(m).forEach(function (it, ii) {
          if (it.needs && info[it.needs] === false) return;   // 설정으로 꺼진 하위 메뉴
          card.appendChild(h('div', { class: 'nav-order-item' }, [h('span', { text: it.label }),
            arrows(tabs, ii, function (l) { navOrder.items[m.id] = l; }, it.label)]));
        });
        box.appendChild(card);
      });
      box.appendChild(h('div', { class: 'user-add' }, [h('button', { type: 'button', class: 'btn', text: '기본 순서로', onclick: function () {
        navOrder = { groups: [], items: {}, visible: navOrder.visible || {} };   // (보이기는 그대로)
        save();
      } })]));
    }
    draw();
    return box;
  }
  /** 설정 > 사용자 (YMPlayer 사용자 관리): 관리자 / 관람자(3D 서재만, 성인 층 허용 여부) */
  function usersPane() {
    var box = h('div', { class: 'users-box' });
    function load() {
      while (box.firstChild) box.removeChild(box.firstChild);
      box.appendChild(h('p', { class: 'muted', text: '로그인할 수 있는 사람. 비밀번호를 바꾸면 그 사람의 다른 기기 로그인은 끊깁니다. ' +
        '관람자는 예전 3D 서재 전용 계정입니다 - 3D 서재는 따로 설치하는 프로그램(bookoasis_3d)이 되어, 그쪽 [설정 > 사용자]에서 계정을 관리합니다.' }));
      var list = h('div', { class: 'about-list' });
      box.appendChild(list);
      api('api/users').then(function (d) {
        d.users.forEach(function (u) {
          var me = u.username === info.user;
          var pw = h('button', { type: 'button', class: 'icon-btn', title: '비밀번호 바꾸기', 'aria-label': '비밀번호 바꾸기', onclick: function () {
            if (me) { changePassword(); return; }
            var v = window.prompt(u.username + '의 새 비밀번호 (6자 이상)');
            if (!v) return;
            api('api/users/password', { username: u.username, password: v })
              .then(function () { toast('비밀번호를 바꿨습니다.', 'success'); }, function (e) { toast(e.message, 'error'); });
          } }, [icon('key')]);
          var del = me ? null : h('button', { type: 'button', class: 'icon-btn', title: '지우기', 'aria-label': '지우기', onclick: function () {
            if (!window.confirm(u.username + ' 사용자를 지울까요?')) return;
            api('api/users/delete', { username: u.username }).then(load, function (e) { toast(e.message, 'error'); });
          } }, [icon('trash')]);
          var roleSel = h('select', { class: 'input', title: '권한', 'aria-label': u.username + ' 권한' }, [
            h('option', { value: 'admin', text: '관리자' }), h('option', { value: 'viewer', text: '관람자' }),
            h('option', { value: 'viewer+adult', text: '관람자 (성인 층 허용)' })]);
          roleSel.value = u.role === 'viewer' ? (u.adult ? 'viewer+adult' : 'viewer') : 'admin';
          roleSel.disabled = me;
          roleSel.addEventListener('change', function () {
            var v = roleSel.value;
            api('api/users/role', { username: u.username, role: v === 'admin' ? 'admin' : 'viewer', adult: v === 'viewer+adult' })
              .then(function () { toast('권한을 바꿨습니다.', 'success'); }, function (e) { toast(e.message, 'error'); load(); });
          });
          list.appendChild(h('div', { class: 'about-row' }, [h('span', { text: u.username + (me ? ' (나)' : '') }),
            h('span', { class: 'row-actions' }, [roleSel, pw, del])]));
        });
      }, function (e) { box.appendChild(h('p', { class: 'muted', text: e.message })); });
      var name = h('input', { class: 'input', type: 'text', placeholder: '아이디', autocomplete: 'off' });
      var pass = h('input', { class: 'input', type: 'password', placeholder: '비밀번호 (6자 이상)', autocomplete: 'new-password' });
      var newRole = h('select', { class: 'input', 'aria-label': '권한' }, [
        h('option', { value: 'viewer', text: '관람자 (3D 서재만)' }), h('option', { value: 'viewer+adult', text: '관람자 (성인 층 허용)' }),
        h('option', { value: 'admin', text: '관리자' })]);
      var add = h('button', { type: 'button', class: 'btn btn-accent', text: '추가', onclick: function () {
        var rv = newRole.value;
        api('api/users', { username: name.value.trim(), password: pass.value, role: rv === 'admin' ? 'admin' : 'viewer', adult: rv === 'viewer+adult' })
          .then(function () { toast('추가했습니다.', 'success'); load(); }, function (e) { toast(e.message, 'error'); });
      } });
      box.appendChild(h('h4', { text: '사용자 추가' }));
      box.appendChild(h('div', { class: 'user-add' }, [name, pass, newRole, add]));
    }
    load();
    return box;
  }
  /** 설정 > MCP: Claude Code·Claude Desktop 같은 MCP 클라이언트가 붙을 주소와 토큰 */
  function mcpPane() {
    var box = h('div', { class: 'mcp-box' });
    var url = new URL('mcp', location.href).href;
    function copyBtn(text) {
      return h('button', { type: 'button', class: 'btn', text: '복사', onclick: function () {
        (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject()).then(
          function () { toast('복사했습니다.', 'success'); }, function () { window.prompt('복사하세요', text); });
      } });
    }
    function code(text) { return h('div', { class: 'mcp-code' }, [h('pre', { text: text }), copyBtn(text)]); }
    function draw(st) {
      while (box.firstChild) box.removeChild(box.firstChild);
      box.appendChild(h('p', { class: 'muted', text: 'MCP 클라이언트(Claude Code, Claude Desktop 등)에서 감시 현황·변경 기록·로그를 묻고, ' +
        '경로 반영·재시도·워커 제어, 웹툰 구독·다운로드를 시킬 수 있습니다. 토큰이 있는 사람은 로그인 없이 이 동작을 할 수 있으니 비밀번호처럼 다루세요.' }));
      var list = h('div', { class: 'about-list' });
      list.appendChild(h('div', { class: 'about-row' }, [h('span', { text: '상태' }), h('b', { text: st.enabled ? '켜짐' : '꺼짐' })]));
      list.appendChild(h('div', { class: 'about-row' }, [h('span', { text: '주소' }), h('b', { text: url })]));
      box.appendChild(list);
      if (st.enabled) {
        var masked = h('input', { class: 'input mcp-token', type: 'password', readonly: 'readonly', value: st.token });
        box.appendChild(h('h4', { text: '토큰' }));
        box.appendChild(h('div', { class: 'user-add' }, [masked,
          h('button', { type: 'button', class: 'btn', text: '보기', onclick: function () { masked.type = masked.type === 'password' ? 'text' : 'password'; } }),
          copyBtn(st.token)]));
        box.appendChild(h('h4', { text: 'Claude Code' }));
        box.appendChild(code('claude mcp add --transport http bookoasis ' + url + ' --header "Authorization: Bearer ' + st.token + '"'));
        box.appendChild(h('h4', { text: 'Claude Desktop (claude_desktop_config.json, Node.js 필요)' }));
        box.appendChild(code(JSON.stringify({ mcpServers: { bookoasis: { command: 'npx', args: ['-y', 'mcp-remote', url,
          '--header', 'Authorization: Bearer ' + st.token] } } }, null, 2)));
      }
      var actions = h('div', { class: 'user-add' });
      if (st.overridden) {
        actions.appendChild(h('p', { class: 'muted', text: 'MCP_TOKEN이 실제 환경변수로 지정돼 있어 여기서 바꿀 수 없습니다.' }));
      } else {
        actions.appendChild(h('button', { type: 'button', class: 'btn btn-accent', text: st.enabled ? '새 토큰 만들기' : '켜기 (토큰 만들기)', onclick: function () {
          if (st.enabled && !window.confirm('새 토큰을 만들면 지금 토큰으로 연결한 클라이언트는 끊깁니다. 계속할까요?')) return;
          api('api/mcp', { action: 'generate' }).then(draw, function (e) { toast(e.message, 'error'); });
        } }));
        if (st.enabled) {
          actions.appendChild(h('button', { type: 'button', class: 'btn', text: '끄기', onclick: function () {
            if (!window.confirm('MCP를 끌까요? 토큰이 지워집니다.')) return;
            api('api/mcp', { action: 'disable' }).then(draw, function (e) { toast(e.message, 'error'); });
          } }));
        }
      }
      box.appendChild(actions);
    }
    api('api/mcp').then(draw, function (e) { box.appendChild(h('p', { class: 'muted', text: e.message })); });
    return box;
  }
  /** 내 비밀번호 바꾸기 (YMPlayer와 같음): 바꾸면 다른 기기의 로그인은 끊기고 이 기기는 새 쿠키 */
  function changePassword() {
    var cur = h('input', { class: 'input', type: 'password', placeholder: '지금 비밀번호', autocomplete: 'current-password' });
    var next = h('input', { class: 'input', type: 'password', placeholder: '새 비밀번호 (6자 이상)', autocomplete: 'new-password' });
    var again = h('input', { class: 'input', type: 'password', placeholder: '새 비밀번호 확인', autocomplete: 'new-password' });
    var save = h('button', { type: 'button', class: 'btn btn-accent', text: '바꾸기' });
    var m = modal('비밀번호 변경', h('div', { class: 'pw-fields' }, [cur, next, again,
      h('span', { class: 'muted', text: '바꾸면 다른 기기의 로그인은 끊깁니다.' })]), [save]);
    save.addEventListener('click', function () {
      if (next.value !== again.value) { toast('새 비밀번호 확인이 다릅니다.', 'error'); return; }
      save.disabled = true;
      api('api/auth/password', { current: cur.value, 'new': next.value })
        .then(function () { m.close(); toast('비밀번호를 바꿨습니다.', 'success'); }, function (e) { toast(e.message, 'error'); })
        .then(function () { save.disabled = false; });
    });
    cur.focus();
  }
  function logout() {
    api('api/auth/logout', {}).catch(function () { /* 이미 풀렸어도 로그인 화면으로 */ })
      .then(function () { location.href = 'login'; });
  }

  // ── 원래 탭 막대와 연결 ──
  function tabBar() { return mod && mod.tabsSel ? document.querySelector(mod.tabsSel) : null; }
  function tabButton(tab) { var bar = tabBar(); return bar ? bar.querySelector('[data-tab="' + tab + '"]') : null; }
  function activeTab() {
    if (mod && mod.hashNav) {  // 미니게임: 화면이 지금 띄운 게임
      var hub = window.YmMiniGameHub;
      return (hub && hub.current) || decodeURIComponent((location.hash || '').slice(1));
    }
    var bar = tabBar(), on = bar && bar.querySelector('.is-on, .active');
    return on ? on.getAttribute('data-tab') : '';
  }
  function openTab(tab, push) {
    if (mod && mod.hashNav) {  // 화면이 #게임id 변화를 보고 게임을 바꾼다
      if (location.hash !== '#' + tab) location.hash = tab;
      document.body.classList.remove('nav-open');
      return true;
    }
    var btn = tabButton(tab);
    if (!btn) return false;
    btn.click();
    if (push !== false) { try { history.replaceState(null, '', '#' + tab); } catch (e) { /* 무시 */ } }
    document.body.classList.remove('nav-open');
    window.scrollTo(0, 0);
    return true;
  }

  // ── 위쪽 바 ──
  var verEl = h('span', { class: 'brand-ver' });
  var mark = h('span', { class: 'brand-mark' });
  mark.innerHTML = '<svg class="logo" viewBox="0 0 64 64" aria-hidden="true">' + LOGO_INNER + '</svg>';
  mark.appendChild(verEl);
  // 이름: B·O·A 머리글자만 로고·파비콘과 같은 강조색
  var brandName = h('span', { class: 'brand-name', title: 'BookOasisAssistant' });
  brandName.innerHTML = BRAND_HTML;
  var crumbTab = h('b', { text: '' });
  var crumbMod = h('span', { text: mod ? mod.title : '' });
  var top = h('header', { class: 'topbar' }, [
    h('button', { type: 'button', class: 'icon-btn menu-btn', title: '메뉴', 'aria-label': '메뉴',
      onclick: function () { document.body.classList.toggle('nav-open'); } }, [icon('bars')]),
    h('a', { class: 'brand', href: './' }, [mark, brandName]),
    h('div', { class: 'crumbs' }, [crumbMod, h('span', { class: 'sep', text: '›' }), crumbTab])
  ]);

  // ── 메뉴 순서 (설정 > 메뉴). 서버 값(ui_prefs.json의 nav)을 브라우저에도 적어 두어 다음에 열 때 바로 그 순서로 그린다 ──
  var navOrder = (function () { var n = readJSON(NAV_KEY); return { groups: n.groups || [], items: n.items || {}, visible: n.visible || {} }; })();
  var hiddenMenus = [];   // 서버(/api/modules)가 알려 준 .env MENU_HIDDEN
  /** 사이드 메뉴에 보일까: 설정 > 메뉴에서 정한 것 > .env MENU_HIDDEN > 기본 숨김(DEFAULT_HIDDEN) */
  function shownInNav(id) {
    if (id === 'settings') return true;   // (설정은 늘)
    if (navOrder.visible && Object.prototype.hasOwnProperty.call(navOrder.visible, id)) return !!navOrder.visible[id];
    return hiddenMenus.indexOf(id) < 0 && DEFAULT_HIDDEN.indexOf(id) < 0;
  }
  function applyVisibility() {
    groups.forEach(function (g) {
      var id = g.getAttribute('data-module');
      var m = MENU.filter(function (x) { return x.id === id; })[0];
      g.hidden = !info[pageOf(m)] || !shownInNav(id);
    });
  }
  function byOrder(list, order, key) {  // order에 있는 것은 그 순서로 앞에, 없는 것(새 메뉴)은 원래 순서대로 뒤에
    var rank = {};
    (order || []).forEach(function (id, i) { rank[id] = i; });
    return list.map(function (x, i) { return { x: x, i: i }; }).sort(function (a, b) {
      var ra = key(a.x) in rank ? rank[key(a.x)] : order.length + a.i;
      var rb = key(b.x) in rank ? rank[key(b.x)] : order.length + b.i;
      return ra - rb;
    }).map(function (o) { return o.x; });
  }
  function orderedMenu() { return byOrder(MENU, navOrder.groups, function (m) { return m.id; }); }
  function orderedItems(m) { return byOrder(m.items, navOrder.items[m.id] || [], function (it) { return it.tab; }); }
  function applyNavOrder() {
    var foot = nav.querySelector('.nav-footer');
    orderedMenu().forEach(function (m) {
      var g = nav.querySelector('.nav-group[data-module="' + m.id + '"]');
      if (g) nav.insertBefore(g, foot);
      orderedItems(m).forEach(function (it) {
        var link = m.itemsEl && m.itemsEl.querySelector('.nav-link[data-tab="' + CSS.escape(it.tab) + '"]');
        if (link) m.itemsEl.appendChild(link);
      });
    });
  }

  // ── 사이드바 ──
  var nav = h('nav', { id: 'nav', class: 'sidebar', 'aria-label': '메뉴' });
  var groups = [];
  function openGroup(id) {
    groups.forEach(function (g) {
      var open = g.getAttribute('data-module') === id;
      g.classList.toggle('collapsed', !open);
      g.querySelector('.nav-head').setAttribute('aria-expanded', String(open));
    });
    storeSet(OPEN_KEY, id || '');
  }
  function faIcon(cls) {  // 게임 manifest의 Font Awesome 아이콘
    var span = h('span', { class: 'app-icon', 'aria-hidden': 'true' });
    span.appendChild(h('i', { class: cls }));
    return span;
  }
  function addItem(m, it) {
    var link = h('a', { class: 'nav-link', href: m.href + '#' + it.tab, 'data-tab': it.tab, 'data-module': m.id, 'data-page': pageOf(m) },
      [it.fa ? faIcon(it.fa) : icon(it.icon), h('span', { text: it.label })]);
    if (onPage(m)) {
      link.addEventListener('click', function (ev) {
        if (ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey) return;  // 새 탭으로 열기는 그대로
        if (openTab(it.tab)) ev.preventDefault();
      });
    }
    m.itemsEl.appendChild(link);
  }
  orderedMenu().forEach(function (m) {
    var group = h('div', { class: 'nav-group', 'data-module': m.id });
    group.hidden = !shownInNav(m.id);   // (기본으로 숨긴 묶음은 처음부터 - 서버 답을 받으면 applyVisibility가 다시)
    var head = h('button', { type: 'button', class: 'nav-head nav-toggle', title: m.title + ' 메뉴 펼치기/접기',
      onclick: function () { openGroup(group.classList.contains('collapsed') ? m.id : null); } },
      [h('span', { text: m.title }), icon('chevron-down', 'nav-chevron')]);
    var items = h('div', { class: 'nav-items' });
    m.itemsEl = items;
    orderedItems(m).forEach(function (it) { addItem(m, it); });
    group.appendChild(head);
    group.appendChild(items);
    groups.push(group);
    nav.appendChild(group);
  });
  // 처음에는 지금 화면의 모듈을 펼친다
  openGroup(current || storeGet(OPEN_KEY));

  // 아래 (YMPlayer와 같은 구성): 설정, 그리고 계정 줄 (테마 버튼)
  var who = h('div', { class: 'who' }, [h('b', { text: '' }), h('span', { text: '' })]);
  var avatar = h('span', { class: 'avatar', text: 'A' });
  nav.appendChild(h('div', { class: 'nav-footer' }, [
    h('a', { class: 'nav-link', href: 'settings' },
      [icon('gear'), h('span', { text: '설정' })]),
    h('a', { class: 'nav-link nav-thanks', href: '#', 'aria-label': 'Thanks to', onclick: function (ev) { ev.preventDefault(); openThanks(); } },
      [icon('heart'), h('span', { text: 'Thanks to · 변경 이력' })]),
    h('div', { class: 'nav-account' }, [avatar, who,
      h('button', { type: 'button', class: 'icon-btn', title: '테마', 'aria-label': '테마', onclick: openThemeDialog }, [icon('palette')]),
      h('button', { type: 'button', class: 'icon-btn', title: '비밀번호 변경', 'aria-label': '비밀번호 변경', onclick: changePassword }, [icon('key')]),
      h('button', { type: 'button', class: 'icon-btn', title: '로그아웃', 'aria-label': '로그아웃', onclick: logout }, [icon('right-from-bracket')])])
  ]));

  var scrim = h('div', { class: 'nav-scrim', onclick: function () { document.body.classList.remove('nav-open'); } });

  // 본문을 .main으로 감싼다
  var main = h('main', { id: 'main', class: 'main' });
  while (document.body.firstChild) main.appendChild(document.body.firstChild);
  document.body.appendChild(top);
  document.body.appendChild(nav);
  document.body.appendChild(scrim);
  document.body.appendChild(main);

  // ── 선택 표시: 탭이 바뀌면(화면 안의 다른 버튼으로 바뀐 경우 포함) 메뉴와 위쪽 위치도 따라간다 ──
  var activeGroup = current;
  function syncActive() {
    var tab = activeTab();
    nav.querySelectorAll('.nav-link[data-page="' + current + '"]').forEach(function (a) {
      var on = a.getAttribute('data-tab') === tab;
      a.classList.toggle('active', on);
      if (on) {
        a.setAttribute('aria-current', 'page');
        crumbTab.textContent = a.textContent;
        var gm = MENU.filter(function (x) { return x.id === a.getAttribute('data-module'); })[0];
        if (gm) crumbMod.textContent = gm.title;   // (Plex 스캔 탭이면 위쪽 위치도 Plex 스캔)
        // 같은 화면의 다른 묶음(드라이브 변경 감시 <-> Plex 스캔)으로 옮겨 갔으면 그 묶음을 펼친다
        if (gm && gm.id !== activeGroup) {
          activeGroup = gm.id;
          var gEl = a.closest('.nav-group');
          if (gEl && !gEl.hidden && gEl.classList.contains('collapsed')) openGroup(gm.id);
        }
      } else a.removeAttribute('aria-current');
    });
  }
  var bar = tabBar();
  if (bar && window.MutationObserver) {
    new MutationObserver(syncActive).observe(bar, { subtree: true, attributes: true, attributeFilter: ['class'] });
  }
  function fromHash() {
    var tab = decodeURIComponent((location.hash || '').slice(1));
    if (tab && tabButton(tab)) openTab(tab, false);
    syncActive();
  }
  window.addEventListener('hashchange', fromHash);
  document.addEventListener('mini:mounted', syncActive);  // 미니게임 화면이 게임을 바꿨을 때
  // 설정 화면(settings.html): 예전 설정 창의 내용을 이 화면에 그린다
  var settingsPage = current === 'settings' ? mountSettingsPage() : null;
  fromHash();

  // 켜진 모듈·버전·로그인 이름 (서버의 /api/modules)
  fetch('api/modules', { credentials: 'same-origin' }).then(function (r) { return r.json(); }).then(function (m) {
    hiddenMenus = m.hidden_menus || [];   // 켜져 있어도 사이드바에서만 숨김 (.env MENU_HIDDEN, 기본 brunch)
    var miniMenu = MENU.filter(function (x) { return x.id === 'mini'; })[0];
    (m.games || []).forEach(function (g) {
      var it = { tab: g.id, label: g.name, fa: g.icon };
      miniMenu.items.push(it);
      addItem(miniMenu, it);
    });
    info = m;
    if (m.ui) setDefaults(m.ui);
    if (m.ui && m.ui.nav) {  // 다른 브라우저에서 바꾼 순서·보이기
      navOrder = { groups: m.ui.nav.groups || [], items: m.ui.nav.items || {}, visible: m.ui.nav.visible || {} };
      storeSet(NAV_KEY, JSON.stringify(navOrder));
    }
    applyVisibility();
    if (settingsPage) settingsPage.redraw();   // (설정 화면: 정보·메뉴가 서버 값으로)
    // 설정으로 꺼진 하위 메뉴 숨기기 (needs: /api/modules의 키 - 예: Plex 설정은 gdwplx)
    MENU.forEach(function (g) {
      (g.items || []).forEach(function (it) {
        if (!it.needs || m[it.needs]) return;
        var link = g.itemsEl && g.itemsEl.querySelector('.nav-link[data-tab="' + CSS.escape(it.tab) + '"]');
        if (link) link.hidden = true;
        if (onPage(g)) {
          var btn = tabButton(it.tab);
          if (btn) {
            btn.hidden = true;
            var pane = document.querySelector('[data-pane="' + CSS.escape(it.tab) + '"]');
            if (pane) pane.hidden = true;
            if (btn.classList.contains('is-on') || btn.classList.contains('active') || location.hash === '#' + it.tab) {
              var first = tabBar() && tabBar().querySelector('[data-tab]:not([hidden])');
              if (first) first.click();
            }
          }
        }
      });
    });
    if (m.lib3d_url) {   // 3D 서재 메뉴는 따로 설치한 3D 서재로 (로그인은 그쪽 계정)
      var l3d = MENU.filter(function (x) { return x.id === 'lib3d'; })[0];
      Array.prototype.forEach.call((l3d.itemsEl && l3d.itemsEl.querySelectorAll('.nav-link')) || [], function (a) {
        a.href = m.lib3d_url + '#' + a.getAttribute('data-tab'); a.target = '_blank'; a.rel = 'noopener';
      });
    }
    if (m.tgup_url) {   // 텔레그램 자동 올리기 메뉴는 따로 설치한 tgup으로 (로그인은 그쪽 계정)
      var tg = MENU.filter(function (x) { return x.id === 'tgup'; })[0];
      Array.prototype.forEach.call((tg.itemsEl && tg.itemsEl.querySelectorAll('.nav-link')) || [], function (a) {
        a.href = m.tgup_url + '/#' + a.getAttribute('data-tab'); a.target = '_blank'; a.rel = 'noopener';
      });
    }
    applyNavOrder();  // 서버에서 받은 게임 메뉴도 순서대로
    syncActive();
    // 아이콘 배지: 지금 보는 화면의 모듈 버전 (드라이브 변경 감시 / 웹툰 다운로더 / 미니게임마다 다름)
    var ver = (m.versions && current && m.versions[current]) || m.version;
    if (ver) { verEl.textContent = ver; document.title = document.title + ' · v' + ver; }
    // 새 버전이 있으면 배지를 빨갛게 + 점, 마우스를 올리면 버전과 업데이트 명령 (설정 > 정보에도 나옴)
    var up = m.update || {};
    if (up.available) {
      verEl.classList.add('has-update');
      mark.title = '새 버전 v' + up.latest + ' (지금 v' + up.current + ')\n업데이트: git pull 후 서비스 재시작';
      if (!ver) verEl.textContent = 'NEW';
    } else if (up.latest) {
      mark.title = '최신 버전입니다 (v' + up.current + ')';
    }
    var name = m.user || '?';
    who.firstChild.textContent = name;
    who.lastChild.textContent = m.role === 'viewer' ? '관람자' : '관리자';
    if (m.role === 'viewer') {   // 관람자: 설정 메뉴를 숨긴다 (서버도 막음)
      document.body.classList.add('is-viewer');
      var setLink = nav.querySelector('.nav-footer > .nav-link'); if (setLink) setLink.style.display = 'none';   // hidden은 CSS display에 밀린다
    }
    avatar.textContent = name.slice(0, 1).toUpperCase();
  }).catch(function () {});
})();
