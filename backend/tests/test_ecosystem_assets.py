"""Keep release copies synchronized without requiring the workspace at runtime."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("asset", "source"),
    [
        ("plan_guard", "plan_guard"),
        ("sandbox_bottleneck_advisor", "bottleneck_advisor"),
    ],
)
def test_portable_core(asset, source):
    package = ROOT / "ecosystem_assets" / asset
    integration = ROOT / "backend/app/integrations" / source
    assert (package / asset / "__init__.py").read_bytes() == (
        integration / "__init__.py"
    ).read_bytes()
    if asset == "plan_guard":
        assert (package / asset / "__main__.py").read_bytes() == (
            integration / "__main__.py"
        ).read_bytes()
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf8"))
        assert manifest["package_type"] == "plugin"
        assert (package / manifest["skills"][0]["dir"] / "SKILL.md").is_file()
    else:
        assert (package / "SKILL.md").is_file()
