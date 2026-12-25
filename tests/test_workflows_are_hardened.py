# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""Every workflow runs with the least privilege and within a bound, and every step that decides a gate
can fail it (gate workflows-are-least-privilege-and-bounded).

Planted on 2026-10-14: `permissions: contents: read` taken off `gates.yml`, and every
`timeout-minutes` taken out of it, left the doctor and the suite green — two rules held by words
(V35-08). This holds every workflow under `.github/workflows` to: `contents: read` and nothing more
at the top; a `timeout-minutes` of 1 to 60 on every job; a job's own permissions, where it needs
more, as named scopes and never `write-all`; `persist-credentials: false` on every checkout, so no
later step finds a token in `.git/config`; `pull_request`, never `pull_request_target` or
`workflow_run`; no text of an event pasted into a script; and no step that may fail and pass.

A gate whose row in gates.yaml names a job is held by what the job runs, and the doctor sees only
that a job of that name is there: with the pytest step allowed to fail, ruff's step gone or the
coverage floor at 0, every check was green. So the commands that decide those gates are written
down here, and each must be run whole, on every push and pull request, by a step that can fail.
"""

from __future__ import annotations

import configparser
import copy
import pathlib
import re

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
FOLDER = ROOT / ".github" / "workflows"
SCOPES = ("read", "write", "none")
# the platform writes an expression into a script before the shell reads it, so a title or a branch
# name a stranger chose would be run; what an earlier step of the job gave out is the job's own
PASTED = re.compile(r"\$\{\{(?!\s*steps\.[\w-]+\.outputs\.[\w-]+\s*\}\})")

TAG_COMMIT = 'test "$(git rev-parse HEAD)" = "$(git rev-parse "refs/tags/$TAG^{commit}")"'
DOCTOR = "python3 tools/gates_doctor.py"
ALWAYS = "${{ !cancelled() }}"
LINTS = ["python3 -m ruff check --no-cache skills/thai-docx/scripts tools tests",
         "tests/js/node_modules/.bin/eslint --config tests/js/eslint.config.cjs js"]
SUITE = ["python3 -m coverage run -m pytest -q tests",
         "python3 -W error -m coverage combine -q && python3 -m coverage report"]
MUTANTS = 'python3 tools/run_mutants.py --part "$PART"'
OSV = ("docker://ghcr.io/google/osv-scanner-action",
       {"entrypoint": "osv-scanner",
        "args": "scan source --lockfile=requirements.txt:requirements/dev.txt --lockfile=tests/js/package-lock.json"})
# each job a gate names, and the commands that decide it
DECIDES = {
    "scans": [DOCTOR],
    "commits": [f'python3 tools/{tool}.py --range "$range"' for tool in ("lint_commits", "lint_commit_authors", "lint_credit_lines")],
    "tests": ['test "$MUTANTS" = success', *SUITE],
    "mutants": [MUTANTS],
    "tests-newest": ["python3 -m pytest -q tests"],
    "lint": LINTS,
    "deps": [OSV],
    "pr-description": ["python3 tools/lint_pr_body.py"],
    "codeql": [("github/codeql-action/init", {"languages": "python, javascript-typescript, actions", "queries": "security-extended",
                                              "config": "paths-ignore:\n  - tests/js/node_modules\n"}),
               ("github/codeql-action/analyze", {})],
    "release-mutants": [TAG_COMMIT, MUTANTS],
    "release-check": [TAG_COMMIT, DOCTOR, *LINTS, *SUITE, OSV],
    "release-archive": [TAG_COMMIT, 'python3 tools/package_skill.py --tag "$TAG"'],
}
# and what brings them to run, with no branch or path left out
RUNS_ON = {
    "gates.yml": {"push": None, "pull_request": None},
    "codeql.yml": {"push": {"branches": ["main"]}, "pull_request": None, "schedule": [{"cron": "17 3 * * 1"}]},
}


def workflows(folder: pathlib.Path) -> dict[str, str]:
    """The text of every workflow in a folder, by its name; the platform runs a `.yaml` as it does a `.yml`."""
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.y*ml"))}


def events(flow: dict) -> dict:
    """What a workflow runs on, and what narrows it, whether one name, a list or a mapping says so."""
    on = flow.get("on", flow.get(True)) or {}  # PyYAML reads a bare `on` as the boolean True
    return on if isinstance(on, dict) else dict.fromkeys([on] if isinstance(on, str) else on)


def faults(flow: dict) -> list[str]:
    """What is wrong with one workflow, read as YAML — a line commented out is not a line."""
    out = []
    if flow.get("permissions") != {"contents": "read"}:
        out.append("the workflow grants more than contents: read at the top")
    for event in ("pull_request_target", "workflow_run"):
        if event in events(flow):
            out.append(f"the workflow runs on {event}, with a token that can write and the secrets")
    jobs = flow.get("jobs") or {}
    if not jobs:
        out.append("the workflow has no jobs")
    for name, job in jobs.items():
        bound = job.get("timeout-minutes")
        if isinstance(bound, bool) or not isinstance(bound, int) or not 1 <= bound <= 60:
            out.append(f"job {name} has no timeout-minutes between 1 and 60")
        scopes = job.get("permissions", {})
        if not isinstance(scopes, dict) or any(value not in SCOPES for value in scopes.values()):
            out.append(f"job {name} grants permissions that are not named scopes")
        steps = job.get("steps") or []
        if any("continue-on-error" in part for part in (job, *steps)):
            out.append(f"job {name} may fail and pass")
        for step in steps:
            if str(step.get("uses", "")).startswith("actions/checkout@") and (step.get("with") or {}).get("persist-credentials") is not False:
                out.append(f"job {name} checks out and keeps the token")
            if PASTED.search(str(step.get("run", ""))):
                out.append(f"job {name} pastes an expression into a script")
    return out


def commands(step: dict) -> list:
    """What a step runs that fails its job by failing: its command, each line of a script that stops at
    the first that fails, or the action it uses with what it hands it — the pin is the scans' to read.
    A step that runs on a condition, in another folder or under another shell is none of them."""
    if {"if", "continue-on-error", "shell", "working-directory"} & set(step):
        return []
    if "run" not in step:
        return [(str(step.get("uses", "")).split("@")[0], step.get("with") or {})]
    lines = str(step["run"]).strip().split("\n")
    if len(lines) > 1 and (lines[0] != "set -euo pipefail" or any(line.lstrip().startswith("set +") for line in lines)):
        return []
    return lines


def undecided(texts: dict[str, str]) -> list[str]:
    """Each command that decides a gate and is not run whole where it can fail, and each workflow of
    theirs that a push or a pull request may pass by."""
    flows = {name: yaml.safe_load(text) for name, text in texts.items()}
    jobs = {name: job for flow in flows.values() for name, job in flow["jobs"].items()}
    out = [f"{name} runs on {events(flows.get(name, {}))}, not on {wanted}" for name, wanted in RUNS_ON.items()
           if events(flows.get(name, {})) != wanted]
    for name, wanted in DECIDES.items():
        job = jobs.get(name, {})
        # a job that runs whatever came of the one it waits for is not one that a condition leaves out
        left_out = "continue-on-error" in job or job.get("if", ALWAYS) != ALWAYS
        run = [] if left_out else [command for step in job.get("steps", []) for command in commands(step)]
        out += [f"job {name} does not run {command}" for command in wanted if command not in run]
    return out


def test_every_workflow_runs_with_least_privilege_and_a_bound():
    texts = workflows(FOLDER)
    assert len(texts) >= 5, list(texts)
    for name, text in texts.items():
        assert faults(yaml.safe_load(text)) == [], name


def test_every_step_that_decides_a_gate_runs_whole_and_can_fail():
    index = yaml.safe_load((ROOT / "gates.yaml").read_text(encoding="utf-8"))["gates"]
    held_by_a_job = {row["enforced_by"]["job"] for row in index if row["kind"] in ("job", "step") and row["severity"] == "blocking"}
    assert held_by_a_job == set(DECIDES), "a gate names a job whose commands are not written down here"
    assert undecided(workflows(FOLDER)) == []
    # `coverage report` decides by the floor in a file of its own, read here as coverage reads it
    coverage = configparser.ConfigParser()
    coverage.read(ROOT / ".coveragerc", encoding="utf-8")
    assert coverage.getfloat("report", "fail_under") >= 97 and coverage.getboolean("run", "branch")


def test_a_workflow_is_read_whatever_its_extension(tmp_path):
    """The platform runs `extra.yaml` as it runs `extra.yml`; read by one extension, a workflow under the
    other could run a stranger's code with a token that can write, and every check stay green."""
    for name in ("one.yml", "other.yaml", "notes.md"):
        (tmp_path / name).write_text("on: [pull_request_target]\npermissions: write-all\njobs: {}\n", encoding="utf-8")
    read = workflows(tmp_path)
    assert list(read) == ["one.yml", "other.yaml"]
    assert all(len(faults(yaml.safe_load(text))) == 3 for text in read.values()), read


def _planted(change) -> list[str]:
    flow = copy.deepcopy(yaml.safe_load(workflows(FOLDER)["gates.yml"]))
    change(flow)
    return faults(flow)


def _drop_permissions(flow):
    del flow["permissions"]


def _write_all(flow):
    flow["permissions"] = "write-all"


def _widen(flow):
    flow["permissions"]["pull-requests"] = "write"


def _no_bound(flow):
    del flow["jobs"]["tests"]["timeout-minutes"]


def _zero_bound(flow):
    flow["jobs"]["tests"]["timeout-minutes"] = 0


def _long_bound(flow):
    flow["jobs"]["tests"]["timeout-minutes"] = 360


def _job_write_all(flow):
    flow["jobs"]["scans"]["permissions"] = "write-all"


def _keep_token(flow):
    flow["jobs"]["scans"]["steps"][0]["with"]["persist-credentials"] = True


def _no_with(flow):
    del flow["jobs"]["scans"]["steps"][0]["with"]


def _target(flow):
    flow[True]["pull_request_target"] = None


def _after_another(flow):
    flow[True]["workflow_run"] = {"workflows": ["codeql"], "types": ["completed"]}


def _step_may_fail(flow):
    flow["jobs"]["tests"]["steps"][-1]["continue-on-error"] = True


def _job_may_fail(flow):
    flow["jobs"]["lint"]["continue-on-error"] = True


def _event_text_in_a_script(flow):
    flow["jobs"]["commits"]["steps"][-1]["run"] += 'echo "${{ github.event.pull_request.title }}"\n'


def _no_jobs(flow):
    flow["jobs"] = {}


@pytest.mark.parametrize("change, said", [
    (_drop_permissions, "more than contents: read"),
    (_write_all, "more than contents: read"),
    (_widen, "more than contents: read"),
    (_no_bound, "job tests has no timeout-minutes"),
    (_zero_bound, "job tests has no timeout-minutes"),
    (_long_bound, "job tests has no timeout-minutes"),
    (_job_write_all, "job scans grants permissions that are not named scopes"),
    (_keep_token, "job scans checks out and keeps the token"),
    (_no_with, "job scans checks out and keeps the token"),
    (_target, "pull_request_target"),
    (_after_another, "workflow_run"),
    (_step_may_fail, "job tests may fail and pass"),
    (_job_may_fail, "job lint may fail and pass"),
    (_event_text_in_a_script, "job commits pastes an expression into a script"),
    (_no_jobs, "no jobs"),
])
def test_each_fault_is_found_on_a_planted_workflow(change, said):
    found = _planted(change)
    assert len(found) == 1 and said in found[0], found
    assert _planted(lambda flow: None) == []


def _run(command: str) -> str:
    return f"      - run: {command}\n"


@pytest.mark.parametrize("workflow, old, new, said", [
    # a step made unable to fail its job
    ("gates.yml", _run(SUITE[0]), _run(SUITE[0]) + "        continue-on-error: true\n", "job tests does not run " + SUITE[0]),
    ("release.yml", _run(SUITE[0]), _run(SUITE[0]) + "        continue-on-error: true\n", "job release-check does not run " + SUITE[0]),
    ("release.yml", _run(MUTANTS), _run(MUTANTS) + "        if: false\n", "job release-mutants does not run " + MUTANTS),
    ("gates.yml", _run(MUTANTS), _run(MUTANTS + " || true"), "job mutants does not run " + MUTANTS),
    ("gates.yml", "        run: test \"$MUTANTS\" = success\n", "        run: test -n \"$MUTANTS\"\n", "job tests does not run test "),
    ("gates.yml", "    if: ${{ !cancelled() }}\n", "    if: ${{ success() }}\n", "job tests does not run "),
    ("gates.yml", _run(DOCTOR), _run(DOCTOR + " || true"), "job scans does not run " + DOCTOR),
    ("release.yml", _run(DOCTOR), _run(DOCTOR + " || true"), "job release-check does not run " + DOCTOR),
    ("gates.yml", _run("python3 -m pytest -q tests"), _run("python3 -m pytest -q tests || true"), "job tests-newest does not run "),
    ("gates.yml", "      - name: eslint\n", "      - name: eslint\n        if: github.event_name == 'push'\n", "job lint does not run " + LINTS[1]),
    ("gates.yml", "set -euo pipefail", "set +e", "job commits does not run "),
    ("gates.yml", "python3 tools/lint_commits.py", "set +e\n          python3 tools/lint_commits.py", "job commits does not run "),
    ("gates.yml", "  lint:\n", "  lint:\n    if: github.event_name == 'push'\n", "job lint does not run "),
    # a step that goes, or runs something else
    ("gates.yml", _run(LINTS[0]), "", "job lint does not run " + LINTS[0]),
    ("gates.yml", _run(SUITE[0]), _run(SUITE[0] + "/test_check.py"), "job tests does not run " + SUITE[0]),
    ("gates.yml", "args: " + OSV[1]["args"], "args: --version", "job deps does not run "),
    ("codeql.yml", "python, javascript-typescript, actions", "python", "job codeql does not run "),
    ("codeql.yml", "          queries: security-extended\n", "", "job codeql does not run "),
    # a push or a pull request nothing reads
    ("gates.yml", "  push:\n  pull_request:\n", "  push:\n    branches: [main]\n", "gates.yml runs on "),
    ("codeql.yml", "  pull_request:\n", "", "codeql.yml runs on "),
])
def test_each_way_a_step_stops_deciding_its_gate_is_named(workflow, old, new, said):
    texts = workflows(FOLDER)
    assert texts[workflow].count(old) == 1, old
    found = undecided({**texts, workflow: texts[workflow].replace(old, new)})
    assert found and all(line.startswith(said) for line in found), found
