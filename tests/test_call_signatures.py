"""같은 모듈 안 함수를 없는 키워드 인자로 부르는 곳이 없는지 (함수 인자를 바꾸고 호출부를 빠뜨린 경우).

예: 2.65 때 kakao_pipeline.ready_at()에서 nums 인자를 뺐는데 작품 처리의 호출 하나가 nums=를 그대로 넘겨
카카오 작품마다 'unexpected keyword argument' 오류로 하루 동안 아무것도 받지 못했다."""
import ast
import glob
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _bad_calls(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    defs = {}
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.args.kwarg:
            a = n.args
            defs[n.name] = {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs}
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in defs:
            bad = {k.arg for k in n.keywords if k.arg} - defs[n.func.id]
            if bad:
                out.append("%s:%d %s(%s)" % (os.path.relpath(path, ROOT), n.lineno, n.func.id, ", ".join(sorted(bad))))
    return out


def test_module_local_calls_use_known_keywords():
    bad = []
    for d in ("wtm", "gdw", "brunch"):
        for path in sorted(glob.glob(os.path.join(ROOT, d, "*.py"))):
            bad += _bad_calls(path)
    assert not bad, "없는 키워드 인자로 부르는 곳: " + "; ".join(bad)


def test_kakao_ready_at_callers():
    """다른 모듈에서 kp.ready_at(...)으로 부르는 곳도"""
    import inspect
    from wtm import kakao_pipeline as kp
    allowed = set(inspect.signature(kp.ready_at).parameters)
    bad = []
    for path in glob.glob(os.path.join(ROOT, "wtm", "*.py")):
        for n in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
            if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) == "ready_at":
                extra = {k.arg for k in n.keywords if k.arg} - allowed
                if extra:
                    bad.append("%s:%d %s" % (os.path.basename(path), n.lineno, extra))
    assert not bad, bad


def test_hidden_menus(monkeypatch):
    from gdw import web
    monkeypatch.delenv("MENU_HIDDEN", raising=False)
    assert web.hidden_menus() == ["brunch"]
    monkeypatch.setenv("MENU_HIDDEN", "")
    assert web.hidden_menus() == []
    monkeypatch.setenv("MENU_HIDDEN", "brunch, mini")
    assert web.hidden_menus() == ["brunch", "mini"]


def test_clean_nav_visible():
    """설정 > 메뉴: 순서와 사이드 메뉴에 보이기 - 모르는 묶음·이상한 값은 버림 (Plex 스캔 gdwplex 포함)"""
    from gdw import web
    out = web._clean_nav({"groups": ["gdwplex", "gdw", "evil", "tgup"], "items": {"gdw": ["events", "log"], "evil": ["x"]},
                          "visible": {"gdwplex": 1, "brunch": False, "evil": True}})
    assert out == {"groups": ["gdwplex", "gdw", "tgup"], "items": {"gdw": ["events", "log"]},
                   "visible": {"gdwplex": True, "brunch": False}}
    assert web._clean_nav(None) == {"groups": [], "items": {}, "visible": {}}


def test_tgup_link(monkeypatch):
    """텔레그램 자동 올리기는 따로 설치하는 tgup: TGUP_URL이 있을 때만 메뉴, /tgup은 그 주소로"""
    from gdw import web
    monkeypatch.delenv("TGUP_URL", raising=False)
    assert web.modules()["tgup"] is False and web.tgup_url() == ""
    monkeypatch.setenv("TGUP_URL", "http://nas:5933/")
    assert web.modules()["tgup"] is True and web.tgup_url() == "http://nas:5933"
