"""The app must import the same files that go into the portable distributions."""

import json
from pathlib import Path

import pytest

from ecosystem_assets import bottleneck_advisor, plan_guard

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("module", [plan_guard, bottleneck_advisor])
def test_portable_core(module):
    asset = module.__name__.split(".")[-1]
    package = ROOT / "ecosystem_assets" / asset
    assert (
        Path(module.__file__).resolve() == (package / asset / "__init__.py").resolve()
    )
    if module is plan_guard:
        assert (package / asset / "__main__.py").is_file()
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf8"))
        assert manifest["package_type"] == "plugin"
        assert (package / manifest["skills"][0]["dir"] / "SKILL.md").is_file()
    else:
        assert (package / "SKILL.md").is_file()
