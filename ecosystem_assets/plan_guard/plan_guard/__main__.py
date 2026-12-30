"""Run python -m plan_guard < input.json from the parent directory."""

import json
import sys

from . import check_plan


def main():
    try:
        data = json.load(sys.stdin.buffer)
        result = check_plan(data["model"], data["plan"])
    except ValueError as exc:
        if hasattr(exc, "errors"):
            issues = [".".join(map(str, e["loc"])) + " " + e["msg"] for e in exc.errors()]
        else:
            issues = [str(exc)]
        result = {"valid": False, "issues": issues}
    except (KeyError, TypeError):
        result = {"valid": False, "issues": ["请提供包含 model 和 plan 的 JSON 对象"]}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
