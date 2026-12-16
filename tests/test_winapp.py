"""kafa 창을 작업 표시줄에서 kafa 로 묶기 — Windows API 는 바꿔 끼운다(합성)."""
from kafa import winapp


def test_brand_app_window_sets_identity_once_the_window_appears():
    calls = []
    seen = iter([[], [], [101]])
    t = winapp.brand_app_window(wait=5, finder=lambda: next(seen, [101]), setter=lambda h, **kw: calls.append((h, kw)),
                                sleep=lambda _s: None)
    t.join(2)
    assert [h for h, _ in calls] == [101]
    kw = calls[0][1]
    assert kw["app_id"] == winapp.APP_ID and kw["name"] == "kafa 세무"
    assert kw["icon"].endswith("kafa.ico,0") and "kafa" in kw["relaunch"]


def test_brand_app_window_gives_up_quietly(monkeypatch):
    t = winapp.brand_app_window(wait=0.05, finder=lambda: [], setter=lambda *a, **k: None, sleep=lambda _s: None)
    t.join(2)
    assert not t.is_alive()
