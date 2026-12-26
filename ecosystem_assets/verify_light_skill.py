"""Check the published CLI without importing any project or SDK packages."""

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def check(example, expectations):
    result = subprocess.run(
        [sys.executable, "-E", "-B", "-S", "scripts/run.py"],
        cwd=ROOT,
        input=(ROOT / "examples" / f"{example}.json").read_bytes(),
        capture_output=True,
        check=True,
        timeout=30,
    )
    output = json.loads(result.stdout)
    for item in expectations:
        actual = output
        for key in item["path"]:
            actual = actual[key]
        expected = item["expected"]
        if actual != expected or type(actual) is not type(expected):
            raise AssertionError(f"{example} {item['path']}: {actual!r} != {expected!r}")


if __name__ == "__main__":
    cases = json.loads((ROOT / "examples/expected.json").read_text(encoding="utf8"))
    for name in ("valid", "invalid"):
        check(name, cases[name])
    print(json.dumps({"skill": cases["skill"], "valid": True, "negative_checked": True}))
