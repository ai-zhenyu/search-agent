"""Terminal interface. All the work happens in orchestrator.answer_question().

Usage:
    python cli.py "your question"
    python cli.py                      (interactive: type questions, empty line to quit)
"""

import sys
import textwrap
from pathlib import Path

import config
from orchestrator import answer_question


def show(question: str) -> None:
    run = answer_question(question, on_progress=print)
    print()
    if run.error:
        print(f"Run stopped early: {run.error}")
    if run.answer:
        print(textwrap.fill(run.answer.text, width=100))
        if run.answer.citations:
            print("\nSources:")
            pages = run.rounds[-1].fetch.pages if run.rounds else []
            for n in sorted({c.source for c in run.answer.citations}):
                url = pages[n - 1].url if 1 <= n <= len(pages) else "(invalid source number)"
                print(f"  [{n}] {url}")
            ok = sum(c.verified for c in run.answer.citations)
            print(f"\nQuotes found verbatim in their source: {ok}/{len(run.answer.citations)}")
            for c in run.answer.citations:
                if not c.verified:
                    print(f'  NOT FOUND in [{c.source}]: "{c.quote[:100]}"')
    print(f"\nCost: {run.usage.get('summary')}")
    print(f"Time: {run.seconds.get('total')}s  |  Log: {Path(config.RUNS_DIR) / (run.run_id + '.json')}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        show(" ".join(sys.argv[1:]))
    else:
        while question := input("\nQuestion (empty to quit): ").strip():
            show(question)
