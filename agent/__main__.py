"""Ask the agent one question.

    uv run python -m agent "What was trading volume in November 2026?"
"""

import os
import sys

from .core import Agent


def main() -> int:
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print('Usage: python -m agent "your question"')
        return 2
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Set ANTHROPIC_API_KEY to use the agent.")
        return 2
    r = Agent().ask(sys.argv[1])
    print(f"[{r.status}] {r.answer}")
    for a in r.assumptions:
        print(f"  assumption: {a}")
    print(f"  metrics: {', '.join(r.metrics_used) or 'none'} | {r.latency_ms} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
