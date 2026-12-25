# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""A release is built from its tag and proven to be, and every page says how to check it the
same way (ADR 0012, 0018).

The review of 0.2.0 found three gaps a workflow run could not show. `actions/checkout` given a
bare tag name looks among the branches first, so a branch named like the tag would be built in
its place. The attestation was verified against the repository only, so one another workflow or
another ref made for the same bytes would pass — and the install guides' command did not even
name the workflow. And the tag was held to the suite but not to the lints or the coverage floor
the gate claiming it names. None of this runs until a tag is pushed, so it is read here.
"""

from __future__ import annotations

import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
RELEASE = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
GATES = (ROOT / ".github" / "workflows" / "gates.yml").read_text(encoding="utf-8")
PAGES = ["README.md", ".github/SECURITY.md", "docs/guide/en/install.md", "docs/guide/th/install.md",
         ".github/workflows/release.yml"]
WORKFLOW = "sayam/thai-docx-skill/.github/workflows/release.yml"


def commands(text: str) -> list[str]:
    """Each `gh attestation verify` command, its continued lines joined, comment marks and
    backquotes and double quotes taken off."""
    joined = re.sub(r"\\\n\s*#?\s*", " ", text).replace("`", " ").replace('"', "")
    joined = re.sub(r"\n\s*(?=--)", " ", joined)  # a Markdown line that goes on with a flag
    return [m.group(0) for m in re.finditer(r"gh attestation verify [^\n]*", joined)]


def test_every_way_to_verify_a_release_names_the_workflow_and_the_tag():
    found = 0
    for page in PAGES:
        for command in commands((ROOT / page).read_text(encoding="utf-8")):
            if "tampered" in command or not re.search(r"\.zip|\$ZIP", command):
                continue  # the workflow's own proof that a changed file fails, or prose naming the command
            found += 1
            workflow = "$GITHUB_REPOSITORY/.github/workflows/release.yml" if "$GITHUB_REPOSITORY" in command else WORKFLOW
            assert "--signer-workflow " + workflow in command, (page, command)
            ref = re.search(r"--source-ref (\S+)", command)
            assert ref is not None, (page, command)
            version = re.search(r"thai-docx-([^ ]+?)\.zip", command)
            if version is not None:  # a page names the archive; the ref names the same release
                assert ref.group(1) == "refs/tags/v" + version.group(1), (page, command)
    assert found >= 8, found


def test_the_release_checks_out_the_tag_as_a_tag_and_proves_it():
    refs = re.findall(r"^\s+ref: (.*)$", RELEASE, re.M)
    assert refs and all(r.startswith("refs/tags/") for r in refs), refs
    assert RELEASE.count('test "$(git rev-parse HEAD)" = "$(git rev-parse "refs/tags/$TAG^{commit}")"') == len(refs)
    assert '[[ "$TAG" =~ ^v[0-9]+\\.[0-9]+\\.[0-9]+$ ]]' in RELEASE  # a dispatch names a release tag or nothing


def release_faults(text: str) -> list[str]:
    """What would let a release go out that its gates never held, read from the workflow as YAML
    — a step commented out, or run only on a condition, is not a step (the review of 0.3.0, F-01:
    eight mutations of release.yml passed a test that looked for substrings)."""
    import yaml
    flow = yaml.safe_load(text)
    out = []
    if flow.get("permissions") != {"contents": "read"}:
        out.append("the workflow's own permissions are more than contents: read")
    jobs = flow.get("jobs", {})
    if jobs.get("release-archive", {}).get("needs") != "release-check":
        out.append("the archive does not wait for release-check")

    def steps(job: str) -> list[dict]:
        return [s for s in jobs.get(job, {}).get("steps", []) if "if" not in s]

    def said(step: dict) -> str:
        return str(step.get("run", "")) + " " + str(step.get("uses", ""))

    if jobs.get("release-check", {}).get("needs") != "release-mutants":
        out.append("release-check does not wait for every mutant")
    check = " ".join(said(s) for job in ("release-mutants", "release-check") for s in steps(job))
    # every command a pull request's gates run, but the commit lint (a pull request's range of
    # commits, which a tag has not) and the newest runtimes (run on every push to main)
    gates = yaml.safe_load(GATES)["jobs"]
    for name, job in gates.items():
        if name in ("commits", "tests-newest"):
            continue
        for step in job.get("steps", []):
            command = said(step).strip()
            if command == 'test "$MUTANTS" = success':  # there `needs` says it: a job skipped stops the archive
                continue
            if command and not str(step.get("uses", "")).startswith(("actions/", "docker://")) and command not in check:
                out.append("release-check does not run: " + command)
    if "osv-scanner" not in check:
        out.append("release-check does not run the OSV scanner")
    if '[ "$GITHUB_REF" = "refs/tags/$TAG" ]' not in check:
        out.append("release-check does not hold the run to the tag it builds")
    if 'git -c gpg.ssh.allowedSignersFile=.github/allowed_signers tag -v "$TAG"' not in check:
        out.append("release-check does not verify the tag's signature")
    if '[ "$(git cat-file -t "refs/tags/$TAG")" = tag ]' not in check:
        out.append("release-check takes a lightweight tag")
    if "gh api users/sayam/ssh_signing_keys" not in check:
        out.append("release-check does not hold .github/allowed_signers to the keys the account lists")
    archive = [said(s) for s in steps("release-archive")]
    at = {key: next((i for i, s in enumerate(archive) if key in s), None)
          for key in ("package_skill.py --tag", 'package_skill.py "dist/', "gh attestation verify tampered.zip", "gh release upload")}
    if None in at.values():
        out.append("release-archive is missing: " + ", ".join(k for k, v in at.items() if v is None))
    elif not at["package_skill.py --tag"] < at['package_skill.py "dist/'] < at["gh release upload"]:
        out.append("release-archive packs before it checks the versions, or attaches before it packs")
    tamper = archive[at["gh attestation verify tampered.zip"]] if at["gh attestation verify tampered.zip"] is not None else ""
    if len(re.findall(r"if gh attestation verify tampered\.zip[^\n]*; then\n[^\n]*; exit 1\n", tamper + "\n")) < 2:
        out.append("a tampered archive that verifies does not stop the release")
    return out


def test_the_tag_passes_the_gates_a_pull_request_passes():
    assert release_faults(RELEASE) == []


def test_a_release_that_skips_its_gates_is_named():
    """The mutations of F-01, each one caught."""
    mutations = {
        "    needs: release-check\n": "",
        "    needs: release-mutants\n": "",
        '        run: python3 tools/package_skill.py --tag "$TAG"\n': '        run: "true"\n',
        "permissions:\n  contents: read\n": "permissions:\n  contents: write\n",
        '            echo "a tampered archive verified — the verifier reads nothing"; exit 1': '            echo "x"; exit 0',
        "      - run: python3 -m coverage run -m pytest -q tests\n": "      # - run: python3 -m coverage run -m pytest -q tests\n",
        '      - run: python3 tools/run_mutants.py --part "$PART"\n': '      - run: python3 tools/run_mutants.py --help\n',
        '      - name: the run is on the tag it builds\n': '      - name: the run is on the tag it builds\n        if: false\n',
        '      - name: the tag is annotated and signed with a key the account lists\n':
            '      - name: the tag is annotated and signed with a key the account lists\n        if: false\n',
    }
    for old, new in mutations.items():
        assert old in RELEASE, old
        assert release_faults(RELEASE.replace(old, new, 1)) != [], old


def test_the_suite_runs_on_the_oldest_and_the_newest_runtimes_promised():
    newest = GATES[GATES.index("  tests-newest:"):]
    newest = newest[:newest.index("\n  # ")]
    assert 'python-version: "3.13"' in newest and 'node-version: "24"' in newest and "pytest -q tests" in newest
    oldest = GATES[GATES.index("  tests:"):GATES.index("  tests-newest:")]
    assert 'python-version: "3.11"' in oldest and 'node-version: "22"' in oldest


def test_a_coverage_file_that_cannot_be_read_fails_the_job():
    """`coverage combine` only warns of a data file it cannot read, then drops it and its lines;
    one test's file-size limit cut such a file at 40 KiB on every run, in CI and at home alike.
    The gates, and so the release (above), and the command CONTRIBUTING gives make it an error."""
    import yaml
    tests = " ".join(str(s.get("run", "")) for s in yaml.safe_load(GATES)["jobs"]["tests"]["steps"])
    contributing = (ROOT / ".github" / "CONTRIBUTING.md").read_text(encoding="utf-8")
    for where, text in (("gates.yml", tests), ("CONTRIBUTING.md", contributing)):
        assert "coverage combine" in text, where
        assert re.findall(r"python3 (?:-W error )?-m coverage combine", text) == ["python3 -W error -m coverage combine"], where


def unpinned(tools: pathlib.Path, pinned: set[str]) -> list[str]:
    """Each module a script under a folder imports that is neither the standard library's, nor the
    skill's, nor a script beside it, and that no requirement pins."""
    package = {"yaml": "pyyaml"}  # where a module and its package have two names
    ours = {"thai_docx", *(tool.stem for tool in tools.rglob("*.py"))}
    out = []
    for tool in sorted(tools.rglob("*.py")):
        for node in ast.walk(ast.parse(tool.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names = [node.module]
            else:
                continue
            for module in sorted({name.split(".")[0] for name in names} - ours - set(sys.stdlib_module_names)):
                if package.get(module, module) not in pinned:
                    out.append(f"{tool.name} imports {module}")
    return out


def test_what_the_tools_import_the_requirements_pin():
    """tools/preflight.py reads YAML and nothing installed it: `import yaml` stopped it in the very
    environment CONTRIBUTING has a contributor build."""
    pinned = {m.group(1).lower() for m in re.finditer(r"^([A-Za-z0-9_.-]+)==", (ROOT / "requirements" / "dev.txt").read_text(encoding="utf-8"), re.M)}
    assert unpinned(ROOT / "tools", pinned) == []
    assert "preflight.py imports yaml" in unpinned(ROOT / "tools", pinned - {"pyyaml"})


def test_a_tool_that_imports_what_nothing_pins_is_named(tmp_path):
    """Whatever the module is called: a tool run by hand imports what its writer has installed, and
    stops, or goes on without it, in the environment everybody else builds."""
    (tmp_path / "checks").mkdir()
    (tmp_path / "one.py").write_text("import json, os.path\nimport two\nfrom thai_docx import build\nimport yaml\n", encoding="utf-8")
    (tmp_path / "two.py").write_text("try:\n    import requests.sessions\nexcept ImportError:\n    requests = None\n", encoding="utf-8")
    (tmp_path / "checks" / "three.py").write_text("def f():\n    from numpy.linalg import norm\n", encoding="utf-8")
    assert unpinned(tmp_path, {"pyyaml"}) == ["three.py imports numpy", "two.py imports requests"]


def test_no_checkout_leaves_its_token_behind():
    """S3: `actions/checkout` writes the job's token into `.git/config` unless told not to, where
    every later step — a test, a tool, a script from the tree — can read it. No job here pushes
    with git, so none keeps it."""
    import yaml
    for path in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
        for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
            for step in job.get("steps", []):
                if str(step.get("uses", "")).startswith("actions/checkout@"):
                    assert (step.get("with") or {}).get("persist-credentials") is False, (path.name, name)


def test_every_job_runs_on_a_runner_named_by_its_version():
    """`ubuntu-latest` moves to a new Ubuntu on GitHub's date, not this project's (26 from
    2026-10-19 [S41]): the zip that is built the same byte for byte, and the attestation, were proven
    on
    24.04. A job names the runner it was proven on, and moving is a change of its own."""
    import yaml
    for path in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
        for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
            assert job.get("runs-on") == "ubuntu-24.04", (path.name, name, job.get("runs-on"))


def test_a_release_never_replaces_an_asset_it_already_has():
    """S4: `gh release upload --clobber` let a second run put other bytes under a published
    release's name. Without it, an asset already there stops the upload."""
    assert "--clobber" not in RELEASE
    assert re.search(r"gh release upload \"\$TAG\" dist/\*\.zip dist/\*\.intoto\.jsonl\s*$", RELEASE, re.M)


def test_the_readme_says_when_scorecard_reads_a_release():
    """F-15 (the review of 0.2.0): Scorecard read v0.2.0 before its signed archive was attached,
    and the badge fell. It runs on a push to main and weekly, never on a release, and the README
    says so; a trigger added or taken away makes that sentence wrong."""
    import yaml
    flow = yaml.safe_load((ROOT / ".github" / "workflows" / "scorecard.yml").read_text(encoding="utf-8"))
    triggers = flow.get("on", flow.get(True))  # YAML 1.1 reads a bare `on` as true
    assert set(triggers) == {"push", "schedule"}, triggers
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert "read on each push to `main` and weekly, not when a release is published" in readme


def test_a_release_tag_is_signed_with_a_key_the_account_lists():
    """F-08 (the review of 0.2.0): release tags were lightweight and unsigned, and nothing stopped
    one being moved to another commit and released again. The `release-tags` ruleset now keeps a
    `v*` tag from being deleted or moved — a setting, recorded, not a file a test can read — and
    the release refuses a tag that is not annotated and signed with a key in
    `.github/allowed_signers`, each of which the maintainer's account lists as a signing key."""
    signers = [line.split() for line in (ROOT / ".github" / "allowed_signers").read_text(encoding="utf-8").splitlines()
               if line.strip() and not line.startswith("#")]
    assert signers and all(len(s) == 4 and s[1] == 'namespaces="git"' and s[2] == "ssh-ed25519" for s in signers), signers
    security = " ".join((ROOT / ".github" / "SECURITY.md").read_text(encoding="utf-8").split())
    assert "git -c gpg.ssh.allowedSignersFile=.github/allowed_signers tag -v v<version>" in security
