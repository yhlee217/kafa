"""화면에 보이는 오류 말 — 영어 오류 이름 없이 알아듣는 말로(2026-12-16 사용성 점검 2차)."""
import zipfile

from kafa.screen.actions import ActionError
from kafa.screen.server import _say


def test_known_errors_are_said_as_is():
    assert _say(ActionError("그 수임처를 찾지 못했습니다.")) == "그 수임처를 찾지 못했습니다."


def test_common_errors_in_plain_korean_without_class_names():
    assert "열려 있어" in _say(PermissionError(13, "Permission denied"))
    assert "찾지 못했습니다" in _say(FileNotFoundError(2, "No such file"))
    assert "엑셀로 열리지 않는" in _say(zipfile.BadZipFile("File is not a zip file"))
    msg = _say(ValueError("invalid literal for int()"))
    assert "아드님" in msg and "ValueError" not in msg and "invalid" not in msg
