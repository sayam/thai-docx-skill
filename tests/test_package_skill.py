# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""What a person who only uses the skill receives (ADR 0018): the skill directory and
nothing else, the same bytes on every run, and one version everywhere it is stated.
"""

from __future__ import annotations

import ast
import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = [sys.executable, str(ROOT / "tools" / "package_skill.py")]
sys.path.insert(0, str(ROOT / "tools"))
import package_skill  # noqa: E402


def test_archive_holds_the_skill_directory_and_nothing_else(tmp_path):
    out = tmp_path / "a.zip"
    assert subprocess.run(TOOL + [str(out)], capture_output=True).returncode == 0
    names = zipfile.ZipFile(out).namelist()
    tracked = subprocess.run(["git", "ls-files", "skills/thai-docx"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    assert sorted(names) == sorted("thai-docx/" + name[len("skills/thai-docx/"):] for name in tracked)
    assert {"thai-docx/SKILL.md", "thai-docx/LICENSE.txt", "thai-docx/scripts/thai_docx.js", "thai-docx/scripts/thai_docx/__main__.py"} <= set(names)
    for kept_out in ("tools/", "tests/", "docs/", "gates.yaml", ".github/", "__pycache__"):
        assert not any(kept_out in n for n in names), kept_out


def test_archive_is_the_same_bytes_on_every_run(tmp_path, monkeypatch):
    for name in ("a.zip", "b.zip"):
        subprocess.run(TOOL + [str(tmp_path / name)], check=True, capture_output=True)
    assert (tmp_path / "a.zip").read_bytes() == (tmp_path / "b.zip").read_bytes()
    # bytecode a run leaves in the skill directory is not packed, and changes nothing
    # a copy of the tracked skill, in a repository of its own: what is packed is what git tracks
    repo = tmp_path / "repo"
    copy = repo / "skills" / "thai-docx"
    shutil.copytree(ROOT / "skills" / "thai-docx", copy, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    monkeypatch.setattr(package_skill, "ROOT", repo)
    monkeypatch.setattr(package_skill, "SKILL", copy)
    package_skill.pack(tmp_path / "c.zip")
    (copy / "scripts" / "thai_docx" / "__pycache__").mkdir()
    (copy / "scripts" / "thai_docx" / "__pycache__" / "build.cpython-311.pyc").write_bytes(b"\0")
    (copy / "scripts" / "stray.pyc").write_bytes(b"\0")
    package_skill.pack(tmp_path / "d.zip")
    assert (tmp_path / "c.zip").read_bytes() == (tmp_path / "d.zip").read_bytes() == (tmp_path / "a.zip").read_bytes()


def _a_skill_of_its_own(tmp_path, monkeypatch, files: dict[str, bytes]) -> pathlib.Path:
    """A skill directory of these files in a repository that tracks them, and the packer reading it."""
    skill = tmp_path / "repo" / "skills" / "thai-docx"
    for name, data in files.items():
        (skill / name).parent.mkdir(parents=True, exist_ok=True)
        (skill / name).write_bytes(data)
    for command in (["git", "init", "-q"], ["git", "add", "-A"]):
        subprocess.run(command, cwd=tmp_path / "repo", check=True, capture_output=True)
    monkeypatch.setattr(package_skill, "ROOT", tmp_path / "repo")
    monkeypatch.setattr(package_skill, "SKILL", skill)
    return skill


def test_the_archive_holds_nothing_of_the_machine_that_packed_it(tmp_path, monkeypatch):
    """SECURITY.md has a reader pack the tag again and compare the SHA-256 with the attached archive's:
    "entries are stored, in path order, with fixed dates and modes". Two runs on one machine agree
    whatever is written, so what would differ on another — a file's own date, its mode, what a
    version of zlib makes of it — is read here from the archive, and the whole of it from its hash."""
    skill = _a_skill_of_its_own(tmp_path, monkeypatch, {"scripts/run.py": b"print()\n" * 40, "SKILL.md": b"tracked\n"})
    os.utime(skill / "SKILL.md", (10**9, 10**9))
    (skill / "scripts" / "run.py").chmod(0o755)
    package_skill.pack(tmp_path / "a.zip")
    entries = zipfile.ZipFile(tmp_path / "a.zip").infolist()
    assert [entry.filename for entry in entries] == ["thai-docx/SKILL.md", "thai-docx/scripts/run.py"]
    assert {entry.compress_type for entry in entries} == {zipfile.ZIP_STORED}
    assert {entry.date_time for entry in entries} == {(1980, 1, 1, 0, 0, 0)}
    assert {(entry.create_system, entry.external_attr) for entry in entries} == {(3, 0o644 << 16)}
    assert hashlib.sha256((tmp_path / "a.zip").read_bytes()).hexdigest() == "ff1f8610519c362415741cb73ca5df282f7b2ca2eadb869e8e4034f6062b9e02"


def test_every_stated_version_is_the_same():
    found = package_skill.versions()
    skill, init, bundle = found["SKILL.md metadata.version"], found["thai_docx.__version__"], found["thai_docx.js VERSION"]
    assert skill == init == bundle, found


def test_the_citation_names_the_release_the_changelog_names(tmp_path, monkeypatch):
    """CITATION.cff's version and date were kept by hand and read by nothing; the tag check
    reads them now, and a citation one release behind refuses the tag."""
    assert package_skill.versions()["CITATION.cff version"] == package_skill.versions()["CHANGELOG.md newest release"]
    days = package_skill.dates()
    assert len(set(days.values())) == 1 and "(missing)" not in days.values(), days
    root = tmp_path / "root"
    root.mkdir()
    for name in ("CHANGELOG.md", "CITATION.cff"):
        shutil.copy(ROOT / name, root / name)
    monkeypatch.setattr(package_skill, "ROOT", root)
    cff = (root / "CITATION.cff").read_text(encoding="utf-8")
    (root / "CITATION.cff").write_text(re.sub(r"(?m)^version: .*$", "version: 0.1.9", cff), encoding="utf-8")
    assert package_skill.versions()["CITATION.cff version"] == "0.1.9"
    assert package_skill.main(["--tag", "v" + package_skill.versions()["CHANGELOG.md newest release"]]) == 1
    (root / "CITATION.cff").write_text(re.sub(r"(?m)^date-released: .*$", "date-released: '2026-01-01'", cff), encoding="utf-8")
    assert package_skill.main(["--tag", "v" + package_skill.versions()["CHANGELOG.md newest release"]]) == 1


def test_the_install_pages_name_the_release_the_changelog_names(tmp_path, monkeypatch):
    """The guides' commands name the archive, its bundle, the tag and the pin by hand; at 0.3.1
    they still said 0.3.0 until the documentation audit found them (B-08). The tag check reads
    them, and the README's."""
    newest = package_skill.versions()["CHANGELOG.md newest release"]
    assert set(package_skill.install_page_versions().values()) == {newest}, package_skill.install_page_versions()
    root = tmp_path / "root"
    for name in ["CHANGELOG.md", "CITATION.cff", *package_skill.INSTALL_PAGES]:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, root / name)
    monkeypatch.setattr(package_skill, "ROOT", root)
    monkeypatch.setattr(package_skill, "unread_goldens", lambda version: [])
    assert package_skill.main(["--tag", "v" + newest]) == 0
    page = root / "docs" / "guide" / "th" / "install.md"
    text = page.read_text(encoding="utf-8")
    for old, new in ((f"refs/tags/v{newest}", "refs/tags/v0.1.9"), (f"--pin v{newest}", "--pin v0.1.9"),
                     (f"thai-docx-{newest}.intoto", "thai-docx-0.1.9.intoto")):
        assert old in text, old
        page.write_text(text.replace(old, new, 1), encoding="utf-8")
        assert package_skill.install_page_versions()["docs/guide/th/install.md"] == f"0.1.9, {newest}"
        assert package_skill.main(["--tag", "v" + newest]) == 1, old
    page.write_text(text.replace(newest, "0.1.9"), encoding="utf-8")
    assert package_skill.main(["--tag", "v" + newest]) == 1
    page.unlink()
    assert package_skill.install_page_versions()["docs/guide/th/install.md"] == "(missing)"
    assert package_skill.main(["--tag", "v" + newest]) == 1


def test_the_tag_check_reads_the_release_the_thai_prompt_page_names(tmp_path, monkeypatch):
    """PROMPT.th.md names the archive to attach (`thai-docx-0.3.2.zip`) by hand, and the tag
    check did not read it: a copy of 0.3.3 with every page moved but that one passed (the
    documentation audit of 0.3.3, B-01). The release PR changed it by hand. It is read with the
    install pages."""
    newest = package_skill.versions()["CHANGELOG.md newest release"]
    assert package_skill.install_page_versions()["PROMPT.th.md"] == newest
    root = tmp_path / "root"
    for name in ["CHANGELOG.md", "CITATION.cff", *package_skill.INSTALL_PAGES]:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, root / name)
    monkeypatch.setattr(package_skill, "ROOT", root)
    monkeypatch.setattr(package_skill, "unread_goldens", lambda version: [])
    assert package_skill.main(["--tag", "v" + newest]) == 0
    page = root / "PROMPT.th.md"
    text = page.read_text(encoding="utf-8")
    assert f"thai-docx-{newest}.zip" in text
    page.write_text(text.replace(f"thai-docx-{newest}.zip", "thai-docx-0.1.9.zip"), encoding="utf-8")
    assert package_skill.install_page_versions()["PROMPT.th.md"] == "0.1.9"
    assert package_skill.main(["--tag", "v" + newest]) == 1


def _pages_at_the_tag(tmp_path, monkeypatch) -> tuple[pathlib.Path, str]:
    """A root that holds the pages the tag check reads, as this tree has them, and the release they name."""
    newest = package_skill.versions()["CHANGELOG.md newest release"]
    root = tmp_path / "root"
    for name in ["CHANGELOG.md", "CITATION.cff", *package_skill.INSTALL_PAGES]:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, root / name)
    monkeypatch.setattr(package_skill, "ROOT", root)
    monkeypatch.setattr(package_skill, "unread_goldens", lambda version: [])
    return root, newest


def test_a_release_whose_heading_names_no_day_is_refused(tmp_path, monkeypatch, capsys):
    """The changelog's day was read from the first heading that had one, so a newest release still
    without its day was held to the day of the release before it — the one a CITATION.cff nobody
    moved names too — and the tag passed. The day is the newest heading's own or it is missing, and
    the refusal says what to write: a pushed tag cannot be moved."""
    root, newest = _pages_at_the_tag(tmp_path, monkeypatch)
    assert package_skill.main(["--tag", "v" + newest]) == 0 and capsys.readouterr().err == ""
    changelog, cff = ((root / name).read_text(encoding="utf-8") for name in ("CHANGELOG.md", "CITATION.cff"))
    (_newest, day), (_before, day_before) = re.findall(r"^## \[(\d[^\]]*)\] - (\S+)$", changelog, re.M)[:2]
    (root / "CITATION.cff").write_text(cff.replace(day, day_before), encoding="utf-8")
    for undated in (f"## [{newest}]", f"## [{newest}] - soon"):
        (root / "CHANGELOG.md").write_text(changelog.replace(f"## [{newest}] - {day}", undated, 1), encoding="utf-8")
        assert package_skill.main(["--tag", "v" + newest]) == 1, undated
        said = capsys.readouterr()
        assert '"ok": false' in said.out and f"`## [{newest}] - YYYY-MM-DD`" in said.err and "CITATION.cff" in said.err, said.err
        assert package_skill.dates() == {"CHANGELOG.md newest release date": "(missing)", "CITATION.cff date-released": day_before}, undated


def test_two_days_that_are_both_missing_do_not_agree(tmp_path, monkeypatch, capsys):
    """A day in neither place is one answer twice, and not a day."""
    root, newest = _pages_at_the_tag(tmp_path, monkeypatch)
    for name, day, none in (("CHANGELOG.md", rf"^(## \[{re.escape(newest)}\]) - \S+$", r"\1"), ("CITATION.cff", r"^date-released: .*\n", "")):
        text = (root / name).read_text(encoding="utf-8")
        assert re.search(day, text, re.M), name
        (root / name).write_text(re.sub(day, none, text, count=1, flags=re.M), encoding="utf-8")
    assert set(package_skill.dates().values()) == {"(missing)"}
    assert package_skill.main(["--tag", "v" + newest]) == 1 and "the day of the release" in capsys.readouterr().err


def test_a_release_the_readme_does_not_describe_is_refused(tmp_path, monkeypatch, capsys):
    """README's Status says which release a reader has in front of them, what its build writes and
    where its reading is recorded. It is written by hand at each release and the tag check did not
    read it, so a release could go out under the sentence of the one before. Its first words name
    the version tagged, and so does the first reading record it links; the records of releases
    before it, which it links after, are history."""
    root, newest = _pages_at_the_tag(tmp_path, monkeypatch)
    readme = (root / "README.md").read_text(encoding="utf-8")
    for old, new, words, record in ((f"\nVersion {newest},", "\nVersion 0.1.9,", "0.1.9", newest),
                                    (f"\nVersion {newest},", f"\nVersion {newest}-dev,", f"{newest}-dev", newest),
                                    (f"\nVersion {newest},", "\nThis release,", "(missing)", newest),
                                    (f"-what-v{newest}-was-read-in.md", "-what-v0.1.9-was-read-in.md", newest, "0.1.9"),
                                    ("\n## Status\n", "\n## State\n", "(missing)", "(missing)")):
        assert old in readme, old
        (root / "README.md").write_text(readme.replace(old, new, 1), encoding="utf-8")
        assert package_skill.main(["--tag", "v" + newest]) == 1, new
        said = capsys.readouterr().err.splitlines()
        assert said and all("README.md Status" in line and f"the tag is {newest}" in line for line in said), said
        assert list(package_skill.readme_status().values()) == [words, record], new
    (root / "README.md").write_text(readme, encoding="utf-8")
    assert package_skill.main(["--tag", "v" + newest]) == 0 and capsys.readouterr().err == ""


def test_tag_check_refuses_a_version_nobody_states():
    done = subprocess.run(TOOL + ["--tag", "v99.0.0"], capture_output=True, text=True)
    assert done.returncode == 1 and '"ok": false' in done.stdout


# --- what the installers copy, and what one of them rewrites (ROADMAP, 0.2.0) ---------
#
# `npx skills add` copies the repository subtree `skills/thai-docx/` byte for byte, and
# `gh skill install` copies the same subtree out of the latest release. Neither reads the
# archive this project builds — so the archive and the subtree must be the same files, or a
# user's copy differs from the one the release evidence was written about.


def test_the_archive_is_the_subtree_the_installers_copy(tmp_path):
    """The archive holds the subtree's bytes, file by file — `pack` copies, it does not
    transform. The test beside this one holds the two to the same *names*; this one goes red
    the day packing starts rewriting what it packs, which would put a user who installed with
    `npx skills add` on different bytes from one who downloaded the release."""
    out = tmp_path / "a.zip"
    subprocess.run(TOOL + [str(out)], check=True, capture_output=True)
    with zipfile.ZipFile(out) as z:
        for name in z.namelist():
            on_disk = ROOT / "skills" / "thai-docx" / name[len("thai-docx/"):]
            assert z.read(name) == on_disk.read_bytes(), name


def _front_matter(text: str) -> dict:
    """SKILL.md's front matter, as a reader that knows this one shape: flat `key: value`
    lines and one nested block. Written here rather than taken from a library, so the test
    depends on nothing the project has not declared."""
    block = text.split("---", 2)[1]
    out: dict = {}
    where = out
    for line in block.splitlines():
        if not line.strip():
            continue
        key, _colon, value = line.partition(":")
        value = value.strip()
        if line.startswith("  "):
            where[key.strip()] = value.strip('"')
        elif value == "":
            where = out[key.strip()] = {}
        else:
            where = out
            out[key.strip()] = value.strip('"')
    return out


def _as_an_installer_writes_it(front: dict) -> str:
    """What `gh skill install` does to the front matter it copies: the keys sorted, the
    nested block flattened, every scalar written without its quotes, and its own provenance
    keys added."""
    flat = {}
    for key, value in front.items():
        if isinstance(value, dict):
            flat.update(value)
        else:
            flat[key] = value
    flat["github-repo"] = "sayam/thai-docx-skill"
    flat["github-ref"] = "refs/tags/v" + front["metadata"]["version"]
    return "---\n" + "".join(f"{k}: {flat[k]}\n" for k in sorted(flat)) + "---\n"


def test_the_front_matter_survives_being_written_again():
    """A user's installed copy is not this file: one installer rewrites the front matter,
    sorting the keys, flattening `metadata` and dropping the quotes around a scalar. Nothing
    the skill states may depend on the order, or on `version` being written as a string."""
    front = _front_matter((ROOT / "skills" / "thai-docx" / "SKILL.md").read_text(encoding="utf-8"))
    assert set(front) == {"name", "description", "license", "compatibility", "metadata"}
    assert set(front["metadata"]) == {"author", "version"}

    again = _front_matter(_as_an_installer_writes_it(front) + "\n# thai-docx\n")
    assert again["name"] == front["name"]
    assert again["description"] == front["description"]
    assert again["license"] == front["license"]
    assert again["compatibility"] == front["compatibility"]
    assert again["author"] == front["metadata"]["author"]
    # the one that could change meaning: 0.1.1 unquoted is still the three numbers, and
    # a version of one dot (1.1) would become a number the moment its quotes came off
    assert again["version"] == front["metadata"]["version"]
    assert front["metadata"]["version"].count(".") == 2, front["metadata"]["version"]

    # and the description a rewritten front matter carries is still within the Claude apps'
    # limit, which is what `test_description_fits_the_claude_apps_upload` holds for ours
    assert len(again["description"]) <= 200

    # flattening is lossy if a nested key shares a name with a top-level one: the installer
    # would keep one and drop the other, without saying which
    assert not set(front["metadata"]) & set(front), (set(front["metadata"]) & set(front))


def test_only_what_git_tracks_is_packed(tmp_path, monkeypatch):
    """S5: the archive took every file under the skill's folder, so a file left there by hand —
    a scratch note, a local profile — went into a release. It takes what git tracks."""
    skill = tmp_path / "skills" / "thai-docx"
    (skill / "scripts").mkdir(parents=True)
    (skill / "SKILL.md").write_text("tracked\n", encoding="utf-8")
    (skill / "scripts" / "run.py").write_text("tracked\n", encoding="utf-8")
    (skill / "notes.txt").write_text("left here by hand\n", encoding="utf-8")
    run = lambda *a: subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)  # noqa: E731
    run("init", "-q")
    run("add", "skills/thai-docx/SKILL.md", "skills/thai-docx/scripts/run.py")
    monkeypatch.setattr(package_skill, "ROOT", tmp_path)
    monkeypatch.setattr(package_skill, "SKILL", skill)
    assert [p.relative_to(skill).as_posix() for p in package_skill.files()] == ["SKILL.md", "scripts/run.py"]



def test_a_link_git_tracks_is_not_packed_as_what_it_points_at(tmp_path, monkeypatch):
    """Git tracks a link as a link, and reading one gives the file at its other end: a link out of the
    skill's folder would put a file from outside it, tracked by nothing, into the archive, where the
    installers copy the link. The skill has none; one that gets in stops the packer."""
    skill = _a_skill_of_its_own(tmp_path, monkeypatch, {"SKILL.md": b"tracked\n", "assets/ooxml.json": b"{}\n"})
    (tmp_path / "outside.txt").write_text("not the skill\n", encoding="utf-8")
    (skill / "assets" / "notes.json").symlink_to("../../../../outside.txt")
    assert (skill / "assets" / "notes.json").read_text(encoding="utf-8") == "not the skill\n"
    subprocess.run(["git", "add", "-A"], cwd=tmp_path / "repo", check=True)
    with pytest.raises(SystemExit, match="skills/thai-docx/assets/notes.json is not a file of its own"):
        package_skill.pack(tmp_path / "a.zip")
    assert not (tmp_path / "a.zip").exists()


def test_the_skill_is_packed_as_it_is_committed_on_any_checkout():
    """F-10 (the review of 0.3.0): the archive is packed from the working tree, and Git for Windows
    converts line endings on checkout by default, so a clone there packed other bytes than the ones
    attached. The skill's files are never converted, whatever the clone's setting."""
    import subprocess
    for path in ("skills/thai-docx/SKILL.md", "skills/thai-docx/scripts/thai_docx/build.py",
                 "skills/thai-docx/references/limits.md", "skills/thai-docx/assets/ooxml.json"):
        done = subprocess.run(["git", "check-attr", "text", "eol", "--", path], cwd=ROOT, capture_output=True, text=True)
        assert f"{path}: text: unset" in done.stdout, done.stdout


RECORD = re.compile(r"\bADR \d{4}")  # a decision record by its number: docs/adr/ stays in the repository
HOME = "https://github.com/sayam/thai-docx-skill"


def _packed(*kinds: str) -> list[pathlib.Path]:
    """The skill's files of these kinds, by walking it: a copy that is no repository has the same."""
    found = [p for p in sorted((ROOT / "skills" / "thai-docx").rglob("*")) if p.suffix in kinds]
    assert found, kinds
    return found


def test_no_page_a_user_receives_sends_them_to_a_file_they_do_not_have():
    """A user is given the skill directory alone (ADR 0018), and twelve lines of its pages gave a
    decision's number as the reason, three named a record under docs/evidence/ and one a tool: none
    of them can be opened from the skill. A page says the reason itself, and gives a record it
    wants read as a whole address, of a file that is there."""
    elsewhere = [p.name for p in ROOT.iterdir() if p.name != "skills"]
    folders = [name for name in elsewhere if (ROOT / name).is_dir()]
    alone = {name for name in elsewhere if (ROOT / name).is_file()} - {p.name for p in _packed(".md", ".txt", ".json")}
    assert {"docs", "tools", "tests", "js"} <= set(folders) and "gates.yaml" in alone
    for page in _packed(".md", ".json"):
        text, name = page.read_text(encoding="utf-8"), page.relative_to(ROOT).as_posix()
        assert RECORD.findall(text) == [], name
        for path in re.findall(re.escape(HOME) + r"/(?:blob|tree)/main/([^\s)>\"#]+)", text):
            assert (ROOT / path).exists(), (name, path)
        for word in re.findall(r"[\w.…/-]+", re.sub(r"https?://[^\s)>\"]+", " ", text)):
            word = word.rstrip(".")
            assert word not in alone and not word.startswith((*(folder + "/" for folder in folders), "…/")), (name, word)


def test_no_message_gives_a_record_s_number_for_its_reason():
    """Eight refusals ended in a number, `(ADR 0040 §4)`, and in two of them it was all the reason
    given: a user has no such file, and an agent that passes it on explains nothing. The strings of
    the Python are read here, those of js/ by ESLint (tests/js/eslint.config.cjs). A comment keeps
    its number, which is for whoever changes the code, and the head of each program says where the
    records are."""
    for module in _packed(".py"):
        tree = ast.parse(module.read_text(encoding="utf-8"))
        told = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}  # a docstring is not printed
        said = [node.value for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in told]
        assert [text for text in said if RECORD.search(text)] == [], module.name
    scripts = ROOT / "skills" / "thai-docx" / "scripts"
    for head in ((scripts / "thai_docx" / "__init__.py").read_text(encoding="utf-8"),
                 (scripts / "thai_docx.js").read_text(encoding="utf-8").split("(function (root)", 1)[0]):
        assert "records of the repository: " + HOME + "\n" in head
