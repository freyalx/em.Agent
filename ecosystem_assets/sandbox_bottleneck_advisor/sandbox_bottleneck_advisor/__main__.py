import json
import sys

from . import analyze_experiment_insights
from .contract import Comparison


def main():
    try:
        payload = Comparison.model_validate_json(sys.stdin.buffer.read(), strict=True)
        result = analyze_experiment_insights(**payload.model_dump())
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except ValueError:
        print(
            '{"error":"请核对输入 Schema、唯一运行编号、来单和币种。"}', file=sys.stderr
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
