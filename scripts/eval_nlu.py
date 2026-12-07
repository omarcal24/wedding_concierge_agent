"""Evaluate query understanding against the wedding's nlu_cases.yaml.

    python scripts/eval_nlu.py            # LLM reader (needs LLM_API_KEY) and rule reader
    python scripts/eval_nlu.py --rules    # rule reader only, offline
    python scripts/eval_nlu.py --min-accuracy 0.95   # exit 1 below this (LLM reader)

Each case costs one LLM call. Failures are listed so they can be fixed in the prompt,
the closed lists or the data — and the case stays in the set as a regression test.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.domain.intents import IntentRouter  # noqa: E402
from backend.app.domain.nlu_eval import Report, eval_wedding, evaluate, load_cases  # noqa: E402
from backend.app.domain.understanding import QueryUnderstanding  # noqa: E402
from backend.app.integrations.llm import LLMClient  # noqa: E402


def show(name: str, report: Report) -> None:
    print(f"\n{name}: {report.passed}/{report.total} ({report.accuracy:.0%})")
    for case, problems in report.failures:
        flag = " [llm_only]" if case.llm_only else ""
        print(f"  ✗ {case.text!r}{flag}: {'; '.join(problems)}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rules", action="store_true", help="only the offline rule reader")
    parser.add_argument("--min-accuracy", type=float, default=0.0)
    args = parser.parse_args()

    cases = load_cases()
    router = IntentRouter()
    show("Rules", evaluate(router.understand, cases))
    if args.rules:
        return 0

    settings = get_settings()
    llm = LLMClient(settings)
    if not llm.available:
        print("\nLLM_API_KEY is not set: skipping the LLM reader.")
        return 1
    understanding = QueryUnderstanding(llm, router, timeout=settings.nlu_timeout_seconds)
    wedding = eval_wedding()
    report = evaluate(
        lambda text, dests, prev: understanding.understand(text, dests, prev, wedding),
        cases,
    )
    show(f"LLM ({settings.llm_model or 'gpt-4o-mini'})", report)
    return 0 if report.accuracy >= args.min_accuracy else 1


if __name__ == "__main__":
    sys.exit(main())
