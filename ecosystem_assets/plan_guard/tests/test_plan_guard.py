import asyncio
import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf8"))


from plan_guard import CheckRequest, as_tool, check_plan


@pytest.mark.parametrize(
    "name,valid,reason",
    [
        ("customer", True, ""),
        ("warehouse", False, "仅允许人工"),
        ("approval", False, "复核"),
    ],
)
def test_cli_and_contract(name, valid, reason):
    data = load(f"examples/{name}.json")
    schema = load("schemas/input.json")
    assert schema == CheckRequest.model_json_schema()
    jsonschema.validate(data, schema)
    result = check_plan(**data)
    assert result["valid"] is valid and reason in "".join(result["issues"])
    jsonschema.validate(result, load("schemas/output.json"))
    cli = subprocess.run(
        [sys.executable, "-m", "plan_guard"],
        input=json.dumps(data),
        text=True,
        capture_output=True,
        check=False,
        cwd=ROOT,
    )
    assert cli.returncode == int(not valid) and json.loads(cli.stdout) == result


@pytest.mark.parametrize("role", ["agent", "quality"])
def test_capacity(role):
    data = load("examples/customer.json")
    data["plan"]["role_capacities"] = {role: 0}
    result = check_plan(**data)
    assert not result["valid"] and "无可用容量" in "".join(result["issues"])


def test_missing_reviewer():
    data = load("examples/customer.json")
    data["plan"]["review_rules"] = []
    assert not check_plan(**data)["valid"]


def test_tool():
    from openjiuwen.core.foundation.tool import LocalFunction

    fn = as_tool()
    assert isinstance(fn, LocalFunction)
    for file in (ROOT / "examples").glob("*.json"):
        payload = load(file)
        assert asyncio.run(fn.invoke(payload)) == check_plan(**payload)
