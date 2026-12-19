import importlib
import json
import tomllib
from pathlib import Path

import pytest

RENDERER_DIR = Path(__file__).parents[1]


@pytest.mark.parametrize("module", ["feed", "enrich", "state", "render", "app"])
def test_module_imports(module):
    importlib.import_module(f"ticker.{module}")


def test_fixture_has_aircraft_json_shape():
    data = json.loads((RENDERER_DIR / "tests/fixtures/aircraft_synthetic.json").read_text())
    assert {"now", "messages", "aircraft"} <= data.keys()
    assert all("hex" in aircraft for aircraft in data["aircraft"])


def test_profiles_parse():
    profiles = tomllib.loads((RENDERER_DIR / "profiles.toml").read_text())
    assert {"inkplate", "lcd"} <= profiles.keys()
