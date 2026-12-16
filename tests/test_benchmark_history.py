"""Exercise the CI entry point with local Actions responses and benchmark JSON."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUN = {
    "id": 42,
    "head_repository": {"full_name": "org/project"},
    "head_branch": "trunk",
    "event": "push",
    "conclusion": "success",
    "head_sha": "abcdef",
}


def invoke(tmp_path, *args, first=False):
    return subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "scripts/benchmark_history.py"), *args],
        cwd=tmp_path,
        env=dict(
            os.environ,
            PYTHONUTF8="1",
            GITHUB_REPOSITORY="org/project",
            DEFAULT_BRANCH="trunk",
            GITHUB_RUN_ID="43",
            GITHUB_SERVER_URL="https://example.invalid",
            GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
            GITHUB_OUTPUT=str(tmp_path / "output"),
            FIRST_BENCHMARK="true" if first else "",
        ),
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def select(tmp_path, runs, count):
    (tmp_path / "runs.json").write_text(json.dumps({"total_count": count, "workflow_runs": runs}), encoding="utf-8")
    return invoke(tmp_path, "select", "runs.json")


def sample(path, mean=0.1, name="test_a", **machine):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "machine_info": dict(system="Linux", machine="x86_64", python_implementation="CPython", python_version="3.11.9")
        | machine,
        "benchmarks": [{"fullname": name, "stats": {"mean": mean}}],
    }
    path.write_text(json.dumps(data), encoding="utf-8")


def test_first_run_requires_confirmed_empty_response(tmp_path):
    assert select(tmp_path, [], 0).returncode == 0
    assert (tmp_path / "output").read_text(encoding="utf-8").strip() == "first=true"
    sample(tmp_path / "current.json")
    result = invoke(tmp_path, "check", "current.json", "history", first=True)
    assert result.returncode == 0
    assert "Initial baseline" in result.stdout


def test_source_recorded_before_download(tmp_path):
    assert select(tmp_path, [RUN], 17).returncode == 0
    assert (tmp_path / "output").read_text(encoding="utf-8").strip() == "run_id=42"
    summary = (tmp_path / "summary").read_text(encoding="utf-8")
    assert "org/project/actions/runs/42" in summary and "abcdef" in summary and "trunk" in summary
    sample(tmp_path / "current.json")
    result = invoke(tmp_path, "check", "current.json", "history")
    assert result.returncode == 1 and "found 0" in result.stderr


@pytest.mark.parametrize(
    "runs",
    [
        [],
        [RUN | {"event": "pull_request"}],
        [RUN | {"head_branch": "other"}],
        [RUN | {"head_repository": {"full_name": "fork/project"}}],
        [RUN | {"conclusion": "failure"}],
        [RUN | {"id": 43}],
        [{}],
    ],
)
def test_untrusted_or_incomplete_response_fails(tmp_path, runs):
    assert select(tmp_path, runs, 1).returncode == 1
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(("mean", "code"), [(0.09, 0), (0.11, 0), (0.11001, 1)])
def test_strict_mean_threshold(tmp_path, mean, code):
    sample(tmp_path / "history/Linux/0001_old.json", node="old")
    sample(tmp_path / "current.json", mean, node="new")
    result = invoke(tmp_path, "check", "current.json", "history")
    assert result.returncode == code
    assert "test_a" in result.stdout
    assert ("exceeds 10%" in result.stderr) == bool(code)


@pytest.mark.parametrize(
    "change",
    [
        {"system": "Windows"},
        {"machine": "arm64"},
        {"python_version": "3.12.0"},
        {"python_implementation": "PyPy"},
        {"name": "unrelated"},
        {"mean": 0},
        {"mean": float("nan")},
    ],
)
def test_incomparable_history_fails(tmp_path, change):
    sample(tmp_path / "current.json")
    sample(tmp_path / "history/current.json", **change)
    assert invoke(tmp_path, "check", "current.json", "history").returncode == 1


def test_invalid_or_accumulated_archive_fails(tmp_path):
    sample(tmp_path / "current.json")
    history = tmp_path / "history"
    history.mkdir()
    (history / "bad.json").write_text("{", encoding="utf-8")
    assert invoke(tmp_path, "check", "current.json", "history").returncode == 1
    sample(history / "current.json")
    result = invoke(tmp_path, "check", "current.json", "history")
    assert result.returncode == 1 and "found 2" in result.stderr


CHECK_COMMAND = 'python scripts/benchmark_history.py check "$RUNNER_TEMP/current.json" "$RUNNER_TEMP/benchmark-history"'


def _benchmark_job():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    return workflow.split("\n  benchmark:", 1)[1].split("\n  dependency-review:", 1)[0]


IF_KEY = r"""(?:if|'if'|"if")[ \t]*:"""


def _check_comparison(job):
    # 按当前 CI 缩进切分 step，下载步骤自身有合法的 if。
    steps = re.split(r"^      - ", job, flags=re.MULTILINE)
    assert not re.search(r"^    " + IF_KEY, job, re.MULTILINE), "benchmark job must be unconditional"
    checks = [i for i, step in enumerate(steps[1:], 1) if CHECK_COMMAND in step]
    assert len(checks) == 1, "expected one benchmark comparison"
    step = steps[checks[0]]
    assert not re.search(r"^(?:        )?" + IF_KEY, step, re.MULTILINE), "comparison must be unconditional"
    assert re.search(r"^          FIRST_BENCHMARK: \$\{\{ steps.history.outputs.first \}\}[ \t]*$", step, re.MULTILINE)
    assert re.search(
        r"^        run: \|[ \t]*\n          " + re.escape(CHECK_COMMAND) + r"[ \t]*$", step, re.MULTILINE
    ), "expected an executable comparison command"
    uploads = [i for i, item in enumerate(steps) if "uses: actions/upload-artifact" in item]
    assert uploads and checks[0] < uploads[0], "compare before uploading the current baseline"


@pytest.mark.parametrize(
    ("original", "replacement", "error"),
    [
        ("    needs: test", "    needs: test\n    if: false", "unconditional"),
        ("- name: Check benchmark regression", "- if: false", "unconditional"),
        (
            "- name: Check benchmark regression",
            "- name: Check benchmark regression\n        if: ${{ false }}",
            "unconditional",
        ),
        (CHECK_COMMAND, f"# {CHECK_COMMAND}", "executable"),
        (CHECK_COMMAND, f"echo {CHECK_COMMAND}", "executable"),
    ],
    ids=["job-if", "if-first", "if-expression", "comment", "echo"],
)
def test_comparison_cannot_be_skipped(original, replacement, error):
    job = _benchmark_job()
    assert job.count(original) == 1
    with pytest.raises(AssertionError, match=error):
        _check_comparison(job.replace(original, replacement))


@pytest.mark.parametrize("key", ["if", "'if'", '"if"'])
def test_job_condition_after_steps_cannot_skip_comparison(key):
    with pytest.raises(AssertionError, match="benchmark job must be unconditional"):
        _check_comparison(_benchmark_job() + f"\n    {key}: false\n")


@pytest.mark.parametrize("key", ["'if'", '"if"'])
def test_quoted_comparison_condition_cannot_skip_check(key):
    job = _benchmark_job().replace("- name: Check benchmark regression", f"- {key}: false")
    with pytest.raises(AssertionError, match="comparison must be unconditional"):
        _check_comparison(job)


def test_workflow_download_and_archive_contract():
    job = _benchmark_job()
    _check_comparison(job)
    assert "actions: read" in job and "contents: read" in job and ": write" not in job
    assert "github.event.repository.default_branch" in job and "actions/workflows/ci.yml/runs" in job
    assert 'branch="$DEFAULT_BRANCH" -f event=push -f status=success -F per_page=1' in job
    assert "run-id: ${{ steps.history.outputs.run_id }}" in job and "github-token: ${{ github.token }}" in job
    assert "continue-on-error" not in job and "|| true" not in job
    assert "pytest -m benchmark" in job and "--benchmark-only" not in job
    assert "path: ${{ runner.temp }}/current.json" in job.split("actions/upload-artifact")[1]


def test_only_explicit_source_can_be_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("RESET_BENCHMARK_RUN", "42")
    assert select(tmp_path, [RUN], 1).returncode == 0
    assert (tmp_path / "output").read_text(encoding="utf-8").strip() == "first=true"
    (tmp_path / "output").unlink()
    assert select(tmp_path, [dict(RUN, id=41)], 1).returncode == 0
    assert (tmp_path / "output").read_text(encoding="utf-8").strip() == "run_id=41"


def test_partial_loss_fails(tmp_path):
    sample(tmp_path / "current.json")
    history = tmp_path / "history/current.json"
    sample(history)
    data = json.loads(history.read_text(encoding="utf-8"))
    data["benchmarks"].append(dict(data["benchmarks"][0], fullname="lost"))
    history.write_text(json.dumps(data), encoding="utf-8")
    assert invoke(tmp_path, "check", "current.json", "history").returncode == 1
