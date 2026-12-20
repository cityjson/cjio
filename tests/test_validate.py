import json

import pytest

from cjio import cityjson


class FakeValidator:
    def __init__(self, js):
        self.js = js
        self.validated = False

    def validate(self):
        self.validated = True

    def get_report(self):
        return "report"


def test_validate_passes_document_and_extension_schemas(monkeypatch):
    cm = cityjson.CityJSON()
    cm.j = {
        "type": "CityJSON",
        "version": "2.0",
        "CityObjects": {"building-1": {"type": "Building"}},
        "vertices": [],
        "extensions": {"Generic": {"url": "https://example.org/generic.ext.json"}},
    }
    validators = []

    def make_validator(js):
        validator = FakeValidator(js)
        validators.append(validator)
        return validator

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return b"{}"

    monkeypatch.setattr(cityjson, "MODULE_CJVAL_AVAILABLE", True)
    fake_cjvalpy = type("CJValPy", (), {"CJValidator": staticmethod(make_validator)})()
    monkeypatch.setattr(cityjson, "cjvalpy", fake_cjvalpy, raising=False)
    monkeypatch.setattr(cityjson.urllib.request, "urlopen", lambda url: FakeResponse())

    assert cm.validate() == "report"
    assert len(validators) == 1
    assert json.loads(validators[0].js[0])["CityObjects"] == cm.j["CityObjects"]
    assert validators[0].js[1] == "{}"
    assert validators[0].validated


def test_validate_checks_cjvalpy_availability_before_use(monkeypatch):
    cm = cityjson.CityJSON()
    cm.j = {"type": "CityJSON", "version": "2.0", "CityObjects": {}, "vertices": []}
    monkeypatch.setattr(cityjson, "MODULE_CJVAL_AVAILABLE", False)
    monkeypatch.setattr(cityjson, "cjvalpy", None, raising=False)

    with pytest.raises(ModuleNotFoundError, match="cjvalpy"):
        cm.validate()
