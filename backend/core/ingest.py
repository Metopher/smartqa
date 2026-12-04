"""Step 1 of the pipeline: get the target code, split it into chunks, embed them.

    load_from_github / load_from_zip  ->  code lands in workspace/project_<id>/
    chunk_project                     ->  function-sized pieces with line numbers
    ingest_project                    ->  embeds the chunks and saves them to pgvector

WORKFLOW: step 1 (ingest). Called by the API when a project is created
(load_*) and by graph.ingest_node at the start of every run (ingest_project).
"""

import ast
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

from core import db

# Where cloned / uploaded target projects are stored (gitignored).
WORKSPACE = Path(__file__).resolve().parent.parent / "workspace"

# Folders that never contain the project's own code.
SKIP_DIRS = {".git", ".venv", "venv", "env", "node_modules", "__pycache__",
             "site-packages", "build", "dist", ".smartqa_venv", "smartqa_tests"}

# Local embedding model: small, fast, 384 dimensions (matches vector(384)).
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
_embedder = None  # loaded on first use, then reused


# ---------- loading the target code ----------

def project_dir(project_id):
    """Return the folder where a project's code lives: workspace/project_<id>."""
    return WORKSPACE / f"project_{project_id}"


def load_from_github(project_id, url):
    """Clone a public git repo (latest commit only) into the project's folder.

    Only https:// URLs are accepted: a "URL" such as --upload-pack=<cmd> would
    otherwise be read by git as an option and run a command. The "--" also tells
    git that everything after it is a URL/path, never an option.
    GIT_TERMINAL_PROMPT=0 makes a private repo fail at once instead of hanging
    on a password prompt.
    """
    url = url.strip()
    if not url.startswith("https://"):
        raise ValueError("Only https:// git URLs are supported")
    target = project_dir(project_id)
    shutil.rmtree(target, ignore_errors=True)
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            ["git", "clone", "--depth", "1", "--", url, str(target)],
            check=True, capture_output=True, text=True, timeout=300,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.CalledProcessError as e:
        raise ValueError(f"git clone failed: {e.stderr.strip()[-500:]}") from e
    return target


def load_from_zip(project_id, zip_path):
    """Unzip an uploaded archive into the project's folder.

    If the zip holds a single top folder (as GitHub's "Download ZIP" does),
    its contents are moved up so the project root is the folder itself.
    """
    target = project_dir(project_id)
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)

    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.namelist():
            # Refuse paths like "../../etc/passwd" that would escape the folder.
            dest = (target / member).resolve()
            if not dest.is_relative_to(target.resolve()):
                raise ValueError(f"Unsafe path in zip: {member}")
        zf.extractall(target)

    entries = [p for p in target.iterdir() if p.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        for child in inner.iterdir():
            shutil.move(str(child), target / child.name)
        inner.rmdir()
    shutil.rmtree(target / "__MACOSX", ignore_errors=True)
    return target


def list_python_files(root):
    """Return every .py file under root (relative paths), skipping venvs and caches."""
    root = Path(root)
    files = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
            continue
        files.append(rel)
    return files


# ---------- chunking ----------

def _node_start(node):
    """Return a def/class's first line, including its decorators (e.g. @app.route)."""
    lines = [node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]
    return min(lines)


def _make_chunk(file_path, lines, start, end):
    """Build one chunk dict from 1-based inclusive line numbers."""
    return {
        "file_path": str(file_path),
        "start_line": start,
        "end_line": end,
        "content": "\n".join(lines[start - 1:end]),
    }


def chunk_file(root, rel_path, max_class_lines=80):
    """Split one Python file into function-sized chunks.

    * every top-level function becomes a chunk
    * a small class is one chunk; a big class is split into its methods
    * the leftover module-level code (imports, app = Flask(...), constants)
      becomes one "module" chunk, because tests need it to know what to import
    A file that fails to parse is kept as a single chunk.
    """
    source = (Path(root) / rel_path).read_text(encoding="utf-8", errors="replace")
    lines = source.splitlines()
    if not lines:
        return []

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [_make_chunk(rel_path, lines, 1, len(lines))]

    chunks = []
    used = set()  # line numbers already inside a function/class chunk
    defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

    for node in tree.body:
        if not isinstance(node, defs):
            continue
        start, end = _node_start(node), node.end_lineno
        used.update(range(start, end + 1))

        is_big_class = isinstance(node, ast.ClassDef) and end - start > max_class_lines
        if not is_big_class:
            chunks.append(_make_chunk(rel_path, lines, start, end))
            continue

        # Big class: the class line plus each method on its own.
        header = f"class {node.name}:  # (methods split into separate chunks)"
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                chunk = _make_chunk(rel_path, lines, _node_start(item), item.end_lineno)
                chunk["content"] = header + "\n" + chunk["content"]
                chunks.append(chunk)

    # Everything outside functions/classes, kept in order, as one chunk.
    rest = [i for i in range(1, len(lines) + 1) if i not in used and lines[i - 1].strip()]
    if rest:
        module_chunk = {
            "file_path": str(rel_path),
            "start_line": rest[0],
            "end_line": rest[-1],
            "content": "\n".join(lines[i - 1] for i in rest),
        }
        chunks.insert(0, module_chunk)

    return chunks


def chunk_project(root):
    """Chunk every Python file in the project and return one flat list."""
    chunks = []
    for rel_path in list_python_files(root):
        chunks.extend(chunk_file(root, rel_path))
    return chunks


# ---------- embedding ----------

def _get_embedder():
    """Load the local embedding model once and reuse it afterwards."""
    global _embedder
    if _embedder is None:
        from fastembed import TextEmbedding  # imported here: loading it is slow
        _embedder = TextEmbedding(EMBED_MODEL)
    return _embedder


def embed_texts(texts):
    """Turn a list of strings into a list of 384-number vectors."""
    return list(_get_embedder().embed(texts))


def embed_query(text):
    """Embed a single search query (e.g. a requirement's description)."""
    return embed_texts([text])[0]


def ingest_project(project_id, root=None):
    """Chunk, embed and store a project's code. Returns the number of chunks saved.

    Each chunk is embedded together with its file path, so a query like
    "withdraw route" also matches code that lives in routes/withdraw.py.
    """
    root = root or project_dir(project_id)
    chunks = chunk_project(root)
    texts = [f"# file: {c['file_path']}\n{c['content']}" for c in chunks]
    for chunk, vector in zip(chunks, embed_texts(texts)):
        chunk["embedding"] = vector

    db.delete_chunks(project_id)
    if chunks:
        db.add_chunks(project_id, chunks)
    return len(chunks)
