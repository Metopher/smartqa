"""Tests for loading code safely and chunking it (pipeline step 1)."""

import zipfile

import pytest

from core import ingest, retrieve


def test_zip_slip_is_rejected(tmp_path):
    """A zip entry like ../../evil.py must not be written outside the project."""
    bad = tmp_path / "slip.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("../../evil.py", "x = 1")
    with pytest.raises(ValueError, match="Unsafe path"):
        ingest.load_from_zip(990_001, bad)


def test_non_zip_file_is_rejected(tmp_path):
    """A file that is not a zip raises instead of half-extracting."""
    fake = tmp_path / "fake.zip"
    fake.write_text("hello")
    with pytest.raises(zipfile.BadZipFile):
        ingest.load_from_zip(990_002, fake)


@pytest.mark.parametrize("url", ["--upload-pack=touch /tmp/pwned", "file:///etc", "git@github.com:a/b.git"])
def test_non_https_git_urls_are_refused(url):
    """Option injection and non-https URLs never reach `git clone`."""
    with pytest.raises(ValueError, match="https://"):
        ingest.load_from_github(990_003, url)


def _write(root, rel, text):
    """Create a file (and its folders) under root."""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_chunking_handles_awkward_files(tmp_path):
    """Syntax errors, decorators, big classes and venv folders are all handled."""
    _write(tmp_path, "pkg/__init__.py", "")
    _write(tmp_path, "pkg/broken.py", "def oops(:\n    pass\n")
    _write(tmp_path, "pkg/deco.py", "import functools\n\n@functools.cache\ndef f(x):\n    return x\n")
    _write(tmp_path, "pkg/big.py", "class Big:\n" + "".join(
        f"    def m{i}(self):\n        return {i}\n\n" for i in range(40)))
    _write(tmp_path, ".venv/lib/skip.py", "x = 1")
    (tmp_path / "pkg/latin1.py").write_bytes("NAME = 'caf\xe9'\n".encode("latin-1"))

    files = [str(p) for p in ingest.list_python_files(tmp_path)]
    assert not any(".venv" in f for f in files)

    chunks = ingest.chunk_project(tmp_path)
    by_file = {}
    for c in chunks:
        by_file.setdefault(c["file_path"], []).append(c)
    assert len(by_file["pkg/broken.py"]) == 1            # kept whole, not lost
    assert len(by_file["pkg/big.py"]) == 40              # big class split per method
    assert any(c["content"].startswith("@functools") for c in by_file["pkg/deco.py"])
    assert "pkg/latin1.py" in by_file                    # non-UTF8 still read
    assert "pkg/__init__.py" not in by_file              # empty file, no chunk


def test_search_finds_the_right_function(project):
    """Ingest the bank demo and check vector search returns the withdraw code."""
    from tests.conftest import EXAMPLES
    ingest.load_from_zip(project, EXAMPLES / "bank_app.zip")
    assert ingest.ingest_project(project) > 0
    top = retrieve.retrieve(project, "take money out of an account", limit=3)
    assert any("def withdraw" in c["content"] for c in top)


def test_empty_project_and_huge_chunks(project):
    """No code means no chunks and empty search; giant chunks are cut in prompts."""
    assert ingest.ingest_project(project) == 0
    assert retrieve.retrieve(project, "anything") == []
    huge = [{"file_path": "a.py", "start_line": 1, "end_line": 9999, "content": "x" * 20_000}]
    assert len(retrieve.format_chunks(huge)) < 4_300
