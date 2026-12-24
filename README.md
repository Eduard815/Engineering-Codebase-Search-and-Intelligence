# Codebase Search

Search and question answering over source code repositories. It indexes functions, classes,
imports and the relationships between them instead of fixed-size pieces of text, and answers
questions with citations to file and line. Everything runs locally, on free models.

- **Hybrid search**: name lookup, keywords and meaning, fused and then reranked.
- **Answers with checked citations**: a citation that matches no retrieved source is removed.
- **Impact analysis**: what could break if a function or class changes, from a dependency graph.
- **History**: which commit, pull request or issue explains a piece of code.
- **Incremental indexing**: after a commit, only what changed is parsed and embedded again.

It can be used from a web page, an HTTP API or the command line, and reads Python and Markdown.

## How it works

```
index   repository -> Tree-sitter -> symbols, imports, calls -> Postgres -> dependency graph
                                  -> one chunk per function  -> embedding + BM25 -> Qdrant

ask     question -> symbol + keyword + semantic search -> rank fusion -> reranker
                 -> language model -> citation check -> answer with file and line
```

Questions such as "what breaks if I change X" are answered from the graph, and questions such
as "which pull request removed Y" from the history. Every edge of the graph says how it was
established, from `exact` (same file) to `name` (a guess by method name).

| Part | Built with |
|---|---|
| API, background worker | FastAPI, Celery, Redis |
| Storage | PostgreSQL, Qdrant |
| Embeddings, reranker | `Qwen3-Embedding-0.6B`, `gte-reranker-modernbert-base` |
| Language model | `qwen2.5-coder:3b` in Ollama, or any server with an OpenAI-compatible API |

## Results

Share of questions with an expected source first, and among the first ten:

| Search mode | httpx: first | top ten | Django: first | top ten | Time (httpx) |
|---|---:|---:|---:|---:|---:|
| symbol | 43.4% | 43.4% | 41.7% | 47.2% | 10 ms |
| keyword | 35.5% | 65.8% | 8.3% | 44.4% | 3 ms |
| semantic | 46.1% | 92.1% | 38.9% | 80.6% | 78 ms |
| hybrid | 72.4% | 93.4% | 72.2% | 80.6% | 117 ms |
| **hybrid + rerank** (default) | **75.0%** | **100.0%** | **66.7%** | **86.1%** | 360 ms |

- **Answers** (httpx): 88.2% cite a source known to answer the question, with no invented
  citation; 2 seconds each.
- **Dependency graph**: it has 94.3% of the calls seen while httpx's own tests ran, and 69.1%
  for Django, which has no type annotations.
- **Speed**: Django (2,825 files) is indexed in 19 minutes; an update of 38 files takes 18 seconds.

Measured with 76 questions on httpx and 36 on Django, on a laptop with an RTX 4050 GPU. The
full reports, with every missed question, are in [benchmarks/reports](benchmarks/reports).

## Run it

Requirements: [uv](https://docs.astral.sh/uv/), Docker with about 13 GB of free space, and
4.5 GB of downloads for the models. An NVIDIA GPU with 6 GB is enough for all three models;
without one, indexing and reranking are very slow.

```bash
docker compose up -d
uv sync
uv run alembic upgrade head
docker compose exec ollama ollama pull qwen2.5-coder:3b
uv run codesearch index https://github.com/encode/httpx --name httpx --ref 0.28.1
uv run codesearch fetch-history --repo httpx --github
uv run uvicorn codesearch.api.app:app
```

The web page is at http://localhost:8000 and the API documentation at http://localhost:8000/docs.
From the command line:

```bash
uv run codesearch search "AsyncClient" --repo httpx
uv run codesearch ask "Where does the client give up after following too many redirects?" --repo httpx
uv run codesearch ask "Which pull request removed the rfc3986 dependency?" --repo httpx
uv run codesearch impact _redirect_method --repo httpx --depth 3
uv run codesearch sync --repo httpx     # move the index to the newest commit
```

`index` also takes the path of a local repository. Settings, including ports, an API key and
the GitHub webhook that keeps an index up to date, are described in [.env.example](.env.example).
Running everything in containers, and what a server would need, is in
[docs/DEPLOY.md](docs/DEPLOY.md).

## Limits

- Search settings and graph rules were tuned on httpx, and the graph rules on Django too, so
  the figures are optimistic for other code. The questions were written by the author.
- Questions in plain words, with no name from the code, are the hardest: the expected function
  comes first for 39% of them on httpx and for 5 of 15 on Django.
- The citation check proves that a source was retrieved, not that the sentence about it is true.
- The graph does not see what is decided at run time, such as `getattr` or Django's
  `Model.objects`.
- `qwen2.5-coder:3b` has a non-commercial licence. `qwen2.5-coder:7b` is Apache 2.0, but needs
  more GPU memory.
- It has not been deployed to a server.

## Checks

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                  # unit tests: no Docker, GPU or model needed
uv run pytest -m integration   # needs `docker compose up -d`
```

The same checks run on every push, together with a build of the Docker image.
