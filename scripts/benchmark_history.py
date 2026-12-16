"""Select a trusted CI run and gate pytest-benchmark JSON results offline."""

import argparse
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

MAX_RATIO = Decimal("1.10")


def report(message: str) -> None:
    print(message)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as stream:
            print(message, file=stream)


def select(path: Path) -> None:
    response = json.loads(path.read_text(encoding="utf-8"))
    runs = response["workflow_runs"]
    count = response["total_count"]
    if type(count) is not int or count < 0 or not isinstance(runs, list) or len(runs) != min(count, 1):
        raise ValueError("Invalid workflow runs response")
    repo = os.environ["GITHUB_REPOSITORY"]
    branch = os.environ["DEFAULT_BRANCH"]
    if not runs:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
            print("first=true", file=stream)
        report(f"First benchmark: no successful ci.yml push on {repo}@{branch}.")
        return

    run = runs[0]
    run_id = run["id"]
    if not (
        type(run_id) is int
        and run_id > 0
        and str(run_id) != os.environ["GITHUB_RUN_ID"]
        and run["head_repository"]["full_name"] == repo
        and run["head_branch"] == branch
        and run["event"] == "push"
        and run["conclusion"] == "success"
    ):
        raise ValueError("Unexpected benchmark source")
    # An explicit reset applies once, only to the named unusable source.
    if str(run_id) == os.getenv("RESET_BENCHMARK_RUN"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
            print("first=true", file=stream)
        report(f"Explicit benchmark reset for {repo}@{branch} run {run_id}.")
        return
    url = f"{os.environ['GITHUB_SERVER_URL']}/{repo}/actions/runs/{run_id}"
    report(f"Benchmark source: {repo}@{branch} ci.yml [run {run_id}]({url}), `{run['head_sha']}`, `benchmark-data`.")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        print(f"run_id={run_id}", file=stream)


def load(path: Path) -> tuple[tuple[str, ...], dict[str, Decimal]]:
    data = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal, parse_int=Decimal)
    machine = data["machine_info"]
    environment = tuple(machine[key] for key in ("system", "machine", "python_implementation", "python_version"))
    if not all(isinstance(value, str) and value for value in environment):
        raise ValueError(f"Invalid machine info in {path}")
    means = {}
    for bench in data["benchmarks"]:
        name = bench["fullname"]
        mean = bench["stats"]["mean"]
        if not isinstance(name, str) or not name or name in means:
            raise ValueError(f"Invalid or duplicate benchmark in {path}")
        if not isinstance(mean, Decimal) or not mean.is_finite() or mean <= 0:
            raise ValueError(f"Invalid mean for {name} in {path}")
        means[name] = mean
    if not means:
        raise ValueError(f"Empty benchmark data in {path}")
    return environment, means


def check(current: Path, history: Path) -> None:
    environment, means = load(current)
    if os.environ.get("FIRST_BENCHMARK") == "true":
        report(f"Initial baseline: {len(means)} benchmarks.")
        return
    # Older autosaves live under a machine-specific directory.
    files = list(history.rglob("*.json"))
    if len(files) != 1:
        raise ValueError(f"Expected one downloaded benchmark JSON, found {len(files)}")
    previous, baseline = load(files[0])
    if environment != previous:
        raise ValueError(f"Benchmark environment changed: {previous} -> {environment}")
    common = means.keys() & baseline.keys()
    if not common:
        raise ValueError("No matching benchmarks")
    if missing := baseline.keys() - means.keys():
        raise ValueError(f"Missing benchmarks: {sorted(missing)}")
    report(f"Compared {len(common)} benchmarks on {' / '.join(environment)} against `{files[0].name}`.\n")
    failed = False
    for name in sorted(common):
        before, after = baseline[name], means[name]
        regression = after > before * MAX_RATIO
        failed |= regression
        report(f"- `{name}`: {before} s → {after} s ({after / before - 1:+.2%})" + (" **FAIL**" if regression else ""))
    if failed:
        raise ValueError("Benchmark mean regression exceeds 10%")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("select").add_argument("runs", type=Path)
    gate = commands.add_parser("check")
    gate.add_argument("current", type=Path)
    gate.add_argument("history", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "select":
            select(args.runs)
        else:
            check(args.current, args.history)
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
        print(f"Benchmark history error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
