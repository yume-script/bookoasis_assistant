# -*- coding: utf-8 -*-
"""오류 문장에서 비밀(봇 토큰·웹훅 주소)을 가린다.

requests는 연결이 끊기면 오류 문장에 요청 주소를 통째로 넣는다
(`Max retries exceeded with url: /bot123:ABC…/sendMessage`). 텔레그램 봇 토큰·디스코드/슬랙 웹훅은 주소 안에 있어서,
그 문장을 그대로 기록(DB의 업로드 오류 칸·알림 결과·로그)에 남기면 화면과 로그에 토큰이 보인다.
"""
import re

_PATTERNS = (
    (re.compile(r"(/bot)\d+:[A-Za-z0-9_-]+"), r"\1***"),                                   # 텔레그램 봇 API
    (re.compile(r"(/api(?:/v\d+)?/webhooks/\d+/)[A-Za-z0-9_.-]+"), r"\1***"),              # 디스코드 웹훅
    (re.compile(r"(hooks\.slack\.com/(?:services|workflows|triggers)/)[A-Za-z0-9_/-]+"), r"\1***"),   # 슬랙 웹훅
)


def redact(text, *secrets):
    """text 안의 봇 토큰·웹훅 비밀 부분과, 따로 넘긴 비밀 문자열(secrets)을 ***로 바꾼다."""
    s = str(text)
    for secret in secrets:
        secret = str(secret or "").strip()
        if len(secret) >= 6:   # 너무 짧은 값은 엉뚱한 글자를 가리므로 넘긴다
            s = s.replace(secret, "***")
    for pattern, repl in _PATTERNS:
        s = pattern.sub(repl, s)
    return s
