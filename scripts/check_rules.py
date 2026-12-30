import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.rules import RULES  # noqa: E402


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = [problem for rule in RULES for problem in rule.check(root)]
    for problem in problems:
        print(f"rule: {problem}")
    print(f"rules: {len(RULES)} checked, {len(problems)} broken")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
