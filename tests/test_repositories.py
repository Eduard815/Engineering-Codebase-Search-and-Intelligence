import stat
from pathlib import Path

from codesearch.indexing.repositories import delete_clone, is_own_clone

URL = "https://github.com/owner/project"


def test_only_a_clone_the_tool_made_is_its_own(tmp_path: Path) -> None:
    repos = tmp_path / "repos"
    clone = repos / "project"
    (clone / "src").mkdir(parents=True)
    elsewhere = tmp_path / "work" / "project"
    elsewhere.mkdir(parents=True)

    assert is_own_clone(URL, clone, repos)
    # A directory the user indexed in place, wherever it is.
    assert not is_own_clone(str(elsewhere), elsewhere, repos)
    assert not is_own_clone(str(clone), clone, repos)
    # A URL, but the files are not where clones are put.
    assert not is_own_clone(URL, elsewhere, repos)
    assert not is_own_clone(URL, clone / "src", repos)
    assert not is_own_clone(URL, repos, repos)
    # Already gone.
    assert not is_own_clone(URL, repos / "missing", repos)


def test_a_clone_is_deleted_together_with_its_read_only_files(tmp_path: Path) -> None:
    clone = tmp_path / "project"
    objects = clone / ".git" / "objects"
    objects.mkdir(parents=True)
    pack = objects / "pack.idx"
    pack.write_bytes(b"as git writes its object files")
    pack.chmod(stat.S_IREAD)
    (clone / "module.py").write_text("x = 1\n", encoding="utf-8")

    delete_clone(clone)

    assert not clone.exists()
    assert tmp_path.exists()
