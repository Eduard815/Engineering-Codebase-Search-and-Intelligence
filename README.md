# Codebase Search

Search and question answering over source code repositories. The system indexes
functions, classes, imports and their relationships (not fixed-size text chunks),
combines exact symbol lookup with keyword and semantic search, and answers
questions with citations to file and line.

Status: parsing, chunking, indexing, hybrid search with reranking, answers with checked
citations from a local language model, a dependency graph with impact analysis, incremental
indexing driven by a background worker and GitHub webhooks, the repository's history
(commits, pull requests, issues), a demo page, tracing, and a Docker image. It runs on a
development machine; it has not been deployed anywhere ([docs/DEPLOY.md](docs/DEPLOY.md)).

What was measured, each with its report under [benchmarks/reports](benchmarks/reports):

| | Result |
|---|---|
| Search on httpx, 76 questions | an expected source first for 75.0%, in the top ten for all |
| Search on Django, 36 questions | first for 66.7%, in the top ten for 86.1% |
| Answers on httpx | 88.2% cite a source known to answer the question; no invented citation |
| Dependency graph, against a trace of each project's own tests | finds 94.3% of the calls that happen in httpx and 69.1% in Django; edges it worked out are right 93-99.8% of the time, edges guessed by name 96.0% and 90.2% |
| Indexing Django (2,825 files, 39,000 chunks) | 19 minutes; an update of 38 files 18 seconds |

## How it works

```
repository -> files -> Tree-sitter -> symbols, imports, references -> Postgres
                                   -> chunks (one per function / class / doc section)
                                        -> embedding + BM25 sparse vector -> Qdrant
```

- **Parsing** ([src/codesearch/parsing](src/codesearch/parsing)): every function, class,
  method and module-level variable with its exact line range, signature and docstring;
  every import; every call, base class and decorator, recorded as written.
- **Chunking** ([src/codesearch/chunking](src/codesearch/chunking)): one chunk per function
  or method. A class is an outline (header, docstring, attributes, method signatures), and so
  is a module. Markdown is split by heading. Each chunk is embedded together with a short
  header saying which file, symbol and enclosing class it belongs to.
- **Search** ([src/codesearch/search](src/codesearch/search)):
  - `symbol`: exact, case-insensitive, dotted-suffix, prefix and typo-tolerant name lookup
    in Postgres.
  - `keyword`: BM25 over code-aware tokens (`validate_access_token` also matches
    `access token`).
  - `semantic`: nearest neighbours of the query embedding.
  - `hybrid` (the default): the three above fused by reciprocal rank fusion, then reordered
    by a cross-encoder. A query that is just a name (`AsyncClient`, `httpx.get`, even a
    misspelled `raise_for_staus`) is treated as a lookup: the symbol table's matches come
    first. A question that mentions a name gets that definition added to the candidates.
- **Answers** ([src/codesearch/answering](src/codesearch/answering)): the best search results
  become numbered sources for a language model, which must cite them as `[1]`, `[2]`. Every
  citation is then checked: one that matches no source the model was given is removed from
  the answer and reported, so a file and line shown to the user is always one that was
  retrieved.

- **Dependency graph** ([src/codesearch/graph](src/codesearch/graph)): the recorded imports,
  calls, base classes and decorators are resolved to the symbols they name, following Python's
  scoping: enclosing functions, the module, imports (through re-exports and `import *`), and
  for `self.x` the class and its base classes; a call on a value is followed through the
  type the code states for it. Each edge carries how it was established: `exact` (same
  file), `import` (followed into another file), `override` (what a subclass may run
  instead) or `name` (a call on a value of unknown type, matched by method name; code
  outside the tests is never matched to a method defined in a test). "What could break if
  I change X" walks the graph backwards from X; a chain of edges is only as sure as its
  weakest link.

- **History** ([src/codesearch/history](src/codesearch/history)): commits are read from
  `git log` with the files each changed; issues and pull requests come from the GitHub API.
  A pull request is tied to the commit it was merged as (the `(#1234)` GitHub appends to a
  squash-merge), and through it to the files it changed. History is indexed in a collection
  of its own, so that searching code is not diluted by discussions about it.

## Requirements

- [uv](https://docs.astral.sh/uv/) (installs Python 3.13 and the dependencies)
- Docker, for Postgres, Qdrant, Redis and Ollama (the local language model). Together with
  the model they need about 13 GB of Docker disk space.
- The default language model, `qwen2.5-coder:3b`, is chosen to fit a 6 GB GPU next to the
  embedding model and the reranker. It is released under the Qwen Research License
  (non-commercial). `qwen2.5-coder:7b` is Apache 2.0 and better, but needs more GPU memory;
  switch with `CODESEARCH_LLM_MODEL`.
- For the default models: about 4.5 GB of downloads (PyTorch, the embedding model
  `Qwen/Qwen3-Embedding-0.6B` and the reranker `Alibaba-NLP/gte-reranker-modernbert-base`).
  An NVIDIA GPU is used when present.

## Run locally

```bash
docker compose up -d
uv sync
uv run alembic upgrade head
uv run codesearch index path/to/a/repository --name myrepo
uv run codesearch search "PaymentService" --repo myrepo
uv run codesearch search "where is the access token validated?" --repo myrepo
uv run codesearch search "validate_access_token" --repo myrepo --mode keyword
docker compose exec ollama ollama pull qwen2.5-coder:3b   # once, 1.9 GB
uv run codesearch ask "How is the access token validated?" --repo myrepo
uv run codesearch impact calculate_price --repo myrepo --depth 3
uv run codesearch ask "What could break if I modify calculate_price?" --repo myrepo
uv run codesearch fetch-history --repo myrepo --github   # commits; issues and PRs too
uv run codesearch search-history "why are cookies sent again" --repo myrepo
uv run codesearch log calculate_price --repo myrepo      # commits that changed it
uv run codesearch ask "Which pull request removed the rfc3986 dependency?" --repo myrepo
uv run codesearch reconcile                              # do Postgres and the vectors agree?
uv run uvicorn codesearch.api.app:app --reload
```

`codesearch index` also accepts a git URL, which is cloned under `data/repos/`;
`codesearch remove` deletes an index, and with it a clone made that way.

`codesearch reconcile` compares what Postgres says is indexed with the vectors actually in
Qdrant, which is written beside it and not in its transaction. A run cut off between the two
leaves vectors without a row; a lost collection leaves rows without a vector. With `--fix`
the first are deleted and the second computed again from the files.

The API listens on http://localhost:8000. That address is also the demo page (below);
interactive API docs are at `/docs`:

| Endpoint | Purpose |
|---|---|
| `GET /` | The demo page |
| `GET /health`, `GET /health/ready` | Process is up; Postgres, Qdrant and Redis answer |
| `GET /repos` | Indexed repositories |
| `GET /repos/{id}/symbols` | Symbols with file and line range; filter by `kind`, `path` |
| `GET /repos/{id}/file?path=` | An indexed file, line by line, to show a citation in its surroundings |
| `POST /ask` `{repo_id, question}` | An answer with checked citations: file, lines and symbol of each source cited |
| `GET /impact?repo_id=&symbol=` | Everything that depends on a symbol, with distance, call site and confidence; `depth=1..5`, `explain=true` adds a description in words |
| `POST /repos/{id}/sync` | Queue an update of the index for a worker; `{"ref": ..., "full": true}` optional |
| `GET /repos/{id}/runs` | Indexing runs: commits, files and chunks changed, duration, error |
| `POST /webhooks/github` | GitHub push events; a signed push to the default branch queues an update |
| `GET /history/search?repo_id=&q=` | Search commits, pull requests and issues |
| `GET /history/symbol?repo_id=&symbol=` | The commits that changed a function or class |
| `GET /search?repo_id=&q=` | Hybrid search; `mode=symbol\|keyword\|semantic` for one mode, `rerank=false` to skip the reranker |

Settings are read from `CODESEARCH_*` environment variables or a `.env` file;
see [.env.example](.env.example). The defaults match `docker-compose.yml`.

If another project already uses a port, set `POSTGRES_PORT`, `QDRANT_PORT` or
`REDIS_PORT` in `.env` together with the matching `CODESEARCH_*_URL`, and pass
`--port` to uvicorn for the API.

The API asks for nothing by default, which is right for one's own machine. With
`CODESEARCH_API_KEY` set, every route except the health checks and the webhook wants
`Authorization: Bearer <key>`, and the demo page asks for the key once. That is one shared
key to keep strangers out of a demo, not user accounts.

## Demo page

The API serves a page at its root, written as plain HTML, CSS and one JavaScript module
([src/codesearch/web](src/codesearch/web)): no build step and no dependency. It has four
tabs over the same endpoints as the table above:

- **Ask**: the answer with each `[n]` as a button that jumps to the source it cites; the
  cited sources with their code; the sources shown to the model but not cited; and a note
  when the validator removed a citation.
- **Search**: any of the four modes, with scores.
- **Impact**: the dependents of a symbol as a graph laid out by distance, each edge coloured
  by how it was established (exact, import, override, name), the same as a table, and the files that
  tend to change with it. *Explain* adds a description in words (see Impact analysis).
- **History**: search over commits, pull requests and issues, and the commits that changed
  a symbol.

Every file and line shown opens the file at those lines; a commit, pull request or issue
links to GitHub. Line numbers appear
beside a piece of code only where they are the file's own: a function is stored as written,
while the outline of a class leaves the method bodies out and is shown unnumbered.

Under each result the page shows where the time went, read from the `Server-Timing` header
the API sets (for example `embed query 209 ms, vector search 48 ms, keyword search 44 ms,
rerank 1.4 s, llm 35.6 s` for the first question after a start, which also waits for Ollama
to load the language model).

The page was checked by hand in a browser against the httpx and Django indexes, in all four
tabs. There are no automated browser tests; the tests check that the page is served, that
every element the script looks up exists, and that every route it calls is one the API has.
Asking for the API key when the server wants one was not tried in a browser.

## Tracing and containers

Each stage of a request is also an OpenTelemetry span. With `CODESEARCH_OTLP_ENDPOINT` set,
traces are exported; `docker compose --profile tracing up -d` starts Jaeger to look at them.

`docker compose --profile app up -d --build` runs the API and a worker in containers, from
one [Dockerfile](Dockerfile). In the image the models run on the CPU, which is enough for
search without the reranker (0.4 s a query) and for nothing else: reranking takes 12 to
28 s a query there, and indexing is five hundred times slower than on the GPU. How to use
the containers and what a real deployment would still need (a GPU or a hosted language
model, TLS, backups) is in [docs/DEPLOY.md](docs/DEPLOY.md). A variant
for an NVIDIA card is written ([docker-compose.gpu.yml](docker-compose.gpu.yml)) but has
never been built or run.

## Incremental indexing

After a commit only what changed is redone:

- **Files.** A file is reprocessed when its content hash differs from the stored one. In a
  clean git checkout only the files `git diff` reports since the indexed commit are read;
  with uncommitted edits or a rewritten history every file is hashed instead.
- **Chunks.** A chunk's id is derived from its file, kind and qualified name, not from its
  text or position. In a changed file, a chunk whose text is the same as before keeps its
  vectors and only gets new line numbers; one function edited means one chunk embedded.
- **Module names.** Adding or removing an `__init__.py` renames every module beside it, so
  those files are redone although their content did not change.
- **The graph** is resolved again for the whole repository: a rename in one file changes
  what a call in any other refers to. Nothing is parsed or embedded for it, and only the
  edges that differ from the stored ones are written.

```bash
uv run codesearch sync --repo httpx --ref 0.28.1                       # in this process
uv run celery -A codesearch.worker worker --pool=solo --loglevel=info  # or: a worker
uv run codesearch sync --repo httpx --reparse   # after upgrading: parse every file again
```

`--reparse` is for an index made by an older version, whose parser recorded less: every file
is read again, and text that did not change keeps its vectors, so nothing is embedded. For
Django that takes about three minutes instead of the nineteen of a full index.

With a worker running, `POST /repos/{id}/sync` and the GitHub webhook queue the update
instead of running it in the request. For the webhook, set `CODESEARCH_GITHUB_WEBHOOK_SECRET`
and in the GitHub repository add a webhook with payload URL `https://<host>/webhooks/github`,
content type `application/json`, the same secret, and the push event. Requests without a
valid HMAC-SHA256 signature get 401; a delivery GitHub repeats is recognised by its id.

Measured on httpx (RTX 4050 laptop GPU, excluding the time to load the embedding model):

| Run | Files | Chunks embedded | Chunks reused | Time |
|---|---|---:|---:|---:|
| Full index at 0.27.2 | 90 | 1,589 | | 72.5 s |
| Update 0.27.2 to 0.28.0 | 44 modified, 1 deleted | 177 | 963 | 24.9 s |
| Update 0.28.0 to 0.28.1 | 5 modified | 7 | 272 | 3.9 s |
| Update with nothing new | none | 0 | 0 | 0.2 s |

Is the result the same as indexing from scratch?

- [tests/integration/test_incremental.py](tests/integration/test_incremental.py) takes a small
  repository through eight commits (an edited function, inserted lines, added, deleted and
  renamed files, a new `__init__.py`, documentation changes). After each one the updated
  index is compared with a fresh one: every row in Postgres and every vector must be equal.
- The httpx index brought from 0.27.2 to 0.28.1 by the two updates above was compared with
  the one built directly at 0.28.1: files, symbols, imports, references, chunks, graph edges
  and sparse vectors identical; dense vectors equal to a cosine similarity of 0.999995 (they
  are computed in half precision on the GPU). Hybrid search with reranking scores the same on
  both.

Not covered: the webhook was exercised with locally signed requests, not with deliveries from
GitHub; GitLab webhooks are not implemented; all repositories share one Qdrant collection, so
BM25 term statistics, and with them keyword scores, shift slightly when another repository is
added.

## A repository thirty times larger

Everything above was built and tuned on httpx: 60 Python files, 18,000 lines. To see what
that hides, [django/django](https://github.com/django/django) 5.2 was indexed with the same
commands: 2,825 Python and Markdown files, 488,000 lines of Python, 58,942 symbols, 38,985
chunks, 174,000 graph edges (157,000 since the resolver guesses less, see Impact
analysis), and the last 5,000 of its 33,000 commits. (Django's documentation is
reStructuredText, which the index does not read.) The timings below are of that day.

| Run (RTX 4050 laptop GPU, model already loaded) | Time |
|---|---:|
| Full index at 5.2 | 19 min 8 s |
| of which: parsing 32 s, embedding 16 min 35 s (39 chunks a second), graph 14 s | |
| Update 5.2 to 5.2.1: 38 files modified, 78 chunks embedded, 2,318 reused | 17.7 s |
| Update with nothing new | 1.6 s |
| Search, median: symbol / keyword / semantic / hybrid / hybrid + rerank | 16 / 5 / 89 / 118 / 431 ms |
| Impact analysis of `Model` (8,546 dependents at depth 2), on the server, after the first request | 0.09 s |

The first attempt took 58 minutes for the index (about 20 of them because the laptop fell
back to battery power and slowed its GPU) and 67 seconds for the same update. What made the
rest of the difference was found by this test and would not have shown on httpx:

| What was wrong | Before | After |
|---|---:|---:|
| Rows were written to Postgres one short list at a time; each such call costs a fixed 45 ms through Docker Desktop, whatever it carries | 12.5 min of the index | 20 s |
| Symbol lookup compared lower-cased names, which no index served, and read every symbol | 300 ms | 16 ms |
| Deleting a file cascaded into the edges, which had no index a cascade could use: one scan of the table per deleted symbol | 4.6 s for 38 files, 92 s for the repository | 0.07 s, 1.2 s |
| An update rewrote all 174,000 edges although a handful differed | 11 s | 4.6 s |
| An update sent new line numbers for every unchanged chunk, moved or not | 5 to 13 s | 2.7 s for all vector writes |
| An update read 5,000 commits in full to learn that none was new | 5 s | 0.3 s |
| Every impact request loaded the whole graph from the database | 1.3 to 2.1 s | 0.04 s after the first |
| After a full index Postgres planned lookups on outdated statistics for a minute or two | 290 ms a lookup | statistics refreshed at the end |

Two things it found were not about speed. Asked about Django's CSRF token, the language
model returned the worked example from its own instructions, which happened to be about a
token, with citations that passed the check because the numbers existed; the instructions
now show only the form of an answer (see Answer benchmark). And its descriptions of what
depends on a symbol were refusals, guesses or loops; they are now built differently (see
Impact analysis).

Search quality on Django is in the Benchmark section. Not measured at this size: memory
while indexing, more than one large repository at once, and anything beyond 39,000 chunks.

## History

For httpx at 0.28.1 the history holds 1,458 commits, 1,645 pull requests and 875 issues
(everything opened up to the indexed commit; later history is about code the index does not
hold). Reading and indexing it took 7 minutes and about 28 anonymous requests to the GitHub API.

Three things are built on it:

- **Questions about the past.** A question such as "which pull request removed the
  dependency on rfc3986?" is answered from history, citing the pull request or commit with a
  link. Which questions count is decided by wording ("why was", "when did", "which commit",
  "pull request", "issue"); anything else is answered from the code as before.
- **The history of a symbol.** `codesearch log` asks git which commits changed the lines a
  function occupies now, following them back through moves and renames of the code around
  it. For `BaseClient._redirect_method` that reaches back to 2019.
- **Files that change together.** Impact analysis adds what the code does not show: for
  `httpx/_config.py`, 17 of its 40 commits also changed `httpx/_client.py` and 14 changed
  `tests/test_config.py`. Commits touching more than 20 files are left out of this count.

[benchmarks/httpx-history.toml](benchmarks/httpx-history.toml) has 15 questions, each
answered by one pull request and its commit
([report](benchmarks/reports/httpx-history.md)):

| Mode | Recall@1 | Recall@5 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| keyword + semantic, fused | 46.7% | 86.7% | 100.0% | 0.646 |
| with reranking | 53.3% | 100.0% | 100.0% | 0.706 |

The first result is the expected one only about half the time. In most other cases it is
closely related: the issue that the pull request fixed, or an earlier pull request on the
same subject. Fifteen questions are few, and they were written by reading the commit log.

Not covered: comments on issues and pull requests are not read, only title and description,
cut at 4,000 characters; GitLab is not supported; the history of a symbol is asked of git on
demand and needs the clone on disk.

## Impact analysis

```
$ codesearch impact _redirect_method --repo httpx --depth 3
httpx._client.BaseClient._redirect_method  (method, httpx/_client.py:494-515)

Direct dependents (1)
  call     exact    httpx._client.BaseClient._build_redirect_request  httpx/_client.py:480

Distance 2 (2)
  call     exact    httpx._client.Client._send_handling_redirects  httpx/_client.py:988
  call     exact    httpx._client.AsyncClient._send_handling_redirects  httpx/_client.py:1704

Distance 3 (2)
  call     exact    httpx._client.Client._send_handling_auth  httpx/_client.py:942
  call     exact    httpx._client.AsyncClient._send_handling_auth  httpx/_client.py:1657
```

For httpx the graph has 3,539 edges: 3,097 calls followed to their definition, 59 to a
method a subclass may run instead, 50 guessed by method name, 242 imports, 67 base classes
and 24 uses. It is resolved again for the whole repository in a few seconds, without parsing
or embedding anything (`codesearch resolve --repo httpx`). A question of the form "what uses
X" or "what breaks if I change X" sent to `/ask` is answered from the graph instead of from
search results.

**Whose method is `value.method()`?** Python does not say, so the resolver reads what the
code does say about the value:

- an annotation on a parameter, an attribute or a return value (`client: Client`,
  `-> Response`, `transport: "BaseTransport | None"`);
- what it was assigned: `client = Client()`, `with Client() as client`,
  `self.transport = transport`, `response = await client.get(url)` where `get` is declared
  to return a Response, `given or Default()`;
- an object a module creates once and others import (`registry = Registry()`);
- that it comes from another package (`pool = httpcore.ConnectionPool()`, `json.loads(...)`),
  in which case the call is to nothing in the repository.

Each edge says how it was established:

| Confidence | Meaning |
|---|---|
| `exact` | followed to a definition in the same file |
| `import` | followed through imports, base classes or declared types into another file |
| `override` | the value is of a known class and a subclass has its own version of the method: which of them runs is decided at run time, so this is a possibility |
| `name` | the type is unknown; matched by method name, and only when one method has that name or the receiver is named after the class (`response.read()` reads a `Response`) |

**In words.** With `--explain` (or *Explain* on the page) the dependents are also described
in sentences. The first paragraph is always written from the graph itself: what uses the
symbol directly, what a change reaches through those, how many tests depend on it. Then the
language model is shown the code of one direct dependent at a time, with the line the
dependency is written on, and asked for a single sentence on how it uses the symbol. A
sentence is kept only if it names the symbol, says what the code does rather than what
"might" happen, and uses no name that is not in the code it was shown; the citation is
attached by the program, so it cannot point at the wrong source. An earlier version gave the
model the whole list and several sources at once: the 3B model copied the list back, looped,
or speculated more often than it wrote something usable. The present version is covered by
tests with a scripted model; **how often the real model passes the checks, and whether the
sentences that pass are true, has not been measured.**

What the graph does not see:

- A name that is only read, not called: a constant, a type annotation, a function passed as
  an argument. Such uses are covered only by the import that brings the name into the file.
- Anything decided at run time: `getattr`, dispatch through dictionaries, monkeypatching,
  attributes a metaclass or a decorator adds (Django's `Model.objects`).
- The type of a value nothing is said about: an unannotated parameter, an element of a
  list, the result of an unannotated function. A call on it is linked by name only under the
  two conditions above, and otherwise not at all.

### How accurate the graph is

The resolver is checked against small repositories whose dependencies are known
([tests/test_graph_resolver.py](tests/test_graph_resolver.py)). On two real projects it was
measured against what really happens: their own tests were run under a tracer
([benchmarks/graph/trace_calls.py](benchmarks/graph/trace_calls.py)) that records which
function called which, and the trace compared with the graph (reports:
[httpx](benchmarks/reports/httpx-graph.md), [Django](benchmarks/reports/django-graph.md)):

```bash
# In an environment of its own that holds httpx's test dependencies, from the httpx checkout:
TRACE_CALLS_ROOT=$PWD TRACE_CALLS_OUT=<project>/data/graph-eval/httpx-calls.json \
    PYTHONPATH=<project>/benchmarks/graph python -m pytest -p trace_calls -p no:cacheprovider
# Django has a test runner of its own; with asgiref, sqlparse and tzdata installed:
TRACE_CALLS_ROOT=<django checkout> TRACE_CALLS_OUT=<project>/data/graph-eval/django-calls.json \
    PYTHONPATH="<django checkout>:<project>/benchmarks/graph" \
    python <project>/benchmarks/graph/trace_django.py utils_tests forms_tests queries ...
# Then, in this project:
uv run codesearch eval-graph data/graph-eval/httpx-calls.json --repo httpx
```

| | httpx 0.28.1 | Django 5.2.1 |
|---|---:|---:|
| Tests run under the tracer | all 1,418 (1 failed, 1 skipped) | 4,978, from 13 of its test packages (3 failed, 152 skipped) |
| Calls seen between two symbols of the repository | 1,728 | 19,495 |
| of which the graph has (recall) | 94.3% | 69.1% |
| the same for calls made outside the tests | 84.3% of 504 | 65.3% of 6,851 |

| Edges of confidence | httpx: call sites judged | right | Django: call sites judged | right |
|---|---:|---:|---:|---:|
| exact | 339 | 96.5% | 4,646 | 96.2% |
| import | 1,643 | 99.8% | 12,722 | 93.0% |
| override | 52 | 78.8% | 2,412 | 26.5% |
| name | 50 | 96.0% | 2,662 | 90.2% |

A claimed call is right if it was seen, and wrong if its line ran and the call went somewhere
else. For `override` the figure means something else: the share of the subclasses that
*could* answer the call which the tests happened to send through that line. It is low on
Django because a method such as `Field.formfield` has dozens of versions.

httpx is annotated throughout and Django not at all, and that is most of the difference in
recall. What the graph lacks on Django is what its design hides from anyone reading the
code: `Model.objects.filter(...)` goes through a manager that a metaclass attaches, the test
client and the template engine are put on a test case by its base class or a decorator, and
forms and fields call each other through attributes filled in at run time. On httpx 99 calls
are missed, 61 of them made by the library into stand-in objects its tests had handed it,
which the graph leaves out on purpose; most of the rest go through a dictionary of classes
or a callback.

**Before and after.** The first measurement was of a resolver that knew nothing of types
([report](benchmarks/reports/httpx-graph-first-run.md)): it found 80.8% of the calls on
httpx, and its 738 guesses by name were right 56.7% of the time, because `client.send()`
was linked to every `send` there was. Reading types turned most of those guesses into
resolved edges (50 remain on httpx; on Django 13,131 of 43,402). For what was left, the
trace showed that a guess among several methods of one name was the wrong thing to make:
right 15% of the time on httpx where the receiver's name said nothing. The rule that
replaced it keeps only the method whose class the receiver is named after. On Django it
kept 2,675 of the 6,413 guesses the trace could judge and 90.0% of them were right, against
54.9% for all of them and 30% for the ones it dropped. It costs recall, since some of the
dropped guesses were right: with every candidate kept, Django's recall was 73.1%.

**Neither project was held out.** The candidate rules were compared on both traces before
one was picked, and several of the rules about types were written after reading which calls
Django's graph guessed or missed. The figures therefore describe the two projects the
resolver was developed on, and are optimistic for a third.

The measurement changed as well, and that has to be said next to the figures. A function
calling itself and `dict(headers)` calling `keys` are no longer counted as calls to find; a
call that passes through a decorator's wrapper is credited to the function that was written
there; a decorator being applied counts as the call it is. For the same graph that moved
httpx's recall from 93.4% to 94.5%; the rest of the way from 80.8% is the resolver.

Limits of this measurement: only what the tests exercise can be judged (on Django the 4,978
tests that were run reached about a quarter of the graph's call sites); calls nobody wrote as a call
(operators, properties, metaclasses) are left out; and two projects, both libraries with
good tests, are not every kind of code.

## Benchmark

[benchmarks/httpx.toml](benchmarks/httpx.toml) holds 76 questions about
[encode/httpx](https://github.com/encode/httpx) 0.28.1, each with the function, class or
documentation section that answers it. A question counts as answered at K when one of its
expected sources is among the first K results; a result from the right file but the wrong
function does not count.

```bash
uv run codesearch index https://github.com/encode/httpx --name httpx --ref 0.28.1
uv run codesearch eval benchmarks/httpx.toml --repo httpx --label hybrid
```

Results ([full report](benchmarks/reports/httpx-hybrid.md), with every missed question;
time is the median for one query on an RTX 4050 laptop GPU):

| Mode | Recall@1 | Recall@5 | Recall@10 | MRR | Time |
|---|---:|---:|---:|---:|---:|
| symbol | 43.4% | 43.4% | 43.4% | 0.434 | 10 ms |
| keyword | 35.5% | 53.9% | 65.8% | 0.434 | 3 ms |
| semantic | 46.1% | 82.9% | 92.1% | 0.594 | 78 ms |
| hybrid (fusion only) | 72.4% | 90.8% | 93.4% | 0.788 | 117 ms |
| hybrid + rerank | 75.0% | 97.4% | 100.0% | 0.825 | 360 ms |

These were measured with Django indexed in the same collection. Before it was, the keyword
row read 34.2% / 53.9% / 64.5% and fusion alone 73.7% / 89.5% / 94.7%: keyword scores
depend on how rare a word is across everything indexed. The other rows did not move.

Recall@1 by kind of question:

| Category | Questions | symbol | keyword | semantic | hybrid | hybrid + rerank |
|---|---:|---:|---:|---:|---:|---:|
| identifier (a bare name) | 12 | 100.0% | 25.0% | 41.7% | 100.0% | 100.0% |
| hard (short, similar, misspelled, re-exported names) | 16 | 100.0% | 31.2% | 31.2% | 93.8% | 100.0% |
| named (a question that mentions a name) | 10 | 50.0% | 70.0% | 80.0% | 100.0% | 90.0% |
| concept (plain words, no identifier) | 28 | 0.0% | 25.0% | 28.6% | 35.7% | 39.3% |
| docs (answer is in the documentation) | 10 | 0.0% | 50.0% | 90.0% | 80.0% | 90.0% |

What the numbers say:

- No single mode is enough: symbol lookup is perfect on names and useless on questions,
  semantic search is the reverse. Hybrid search with reranking matches or beats the best
  single mode in every category, and has an expected source in the top 10 for every question.
- The reranker's gain is in the top 5 and top 10 (Recall@5 from 90.8% to 97.4%) far more
  than in first place (72.4% to 75.0%), and it costs about 240 ms per query. On `named`
  questions it moves the right definition from first to second place once.
- For plain-word questions the first result is the exact expected function only 39% of the
  time. The first result is then often the documentation about it, a test of it, or the
  class that contains it.

Limits of this measurement: the fusion weights and the two thresholds in
[hybrid.py](src/codesearch/search/hybrid.py) were chosen while looking at this same benchmark,
so the hybrid numbers are optimistic for a repository it has not seen. Results did not change
for a keyword weight anywhere between 0.3 and 0.7.

[httpx-baseline.md](benchmarks/reports/httpx-baseline.md) is the earlier run of the three
single modes alone.

### A repository the settings had not seen

[benchmarks/django.toml](benchmarks/django.toml) has 36 questions about Django 5.2.1, written
from knowledge of Django rather than from what the search returned; nothing was tuned
afterwards
([report](benchmarks/reports/django.md)):

| Mode | Recall@1 | Recall@5 | Recall@10 | MRR |
|---|---:|---:|---:|---:|
| symbol | 41.7% | 41.7% | 47.2% | 0.426 |
| keyword | 8.3% | 36.1% | 44.4% | 0.203 |
| semantic | 38.9% | 63.9% | 80.6% | 0.497 |
| hybrid (fusion only) | 72.2% | 77.8% | 80.6% | 0.745 |
| hybrid + rerank | 66.7% | 86.1% | 86.1% | 0.755 |

Names are found as well as on httpx: all 15 `identifier` and `hard` questions have the
expected symbol first. Questions in plain words are where the larger repository costs: of
15, the expected function is first for 5 and in the top ten for 10. Five questions have no
expected source in the top ten at all, against none on httpx. Reranking helps the top five
(77.8% to 86.1%) and hurts first place (72.2% to 66.7%). Thirty-six questions written by the
author of the system are enough to see that, not to measure small differences.

### Another reranker

The same two benchmarks with two other cross-encoders in place of the default
(`CODESEARCH_RERANKER_MODEL`), hybrid search with reranking, time per query:

| Reranker | Parameters | httpx Recall@1 / @5 / @10 | MRR | Time | Django Recall@1 / @5 / @10 | MRR | Time |
|---|---:|---|---:|---:|---|---:|---:|
| none (fusion only) | | 72.4 / 90.8 / 93.4 | 0.788 | 117 ms | 72.2 / 77.8 / 80.6 | 0.745 | 118 ms |
| `Alibaba-NLP/gte-reranker-modernbert-base` (default) | 149 M | 75.0 / 97.4 / 100.0 | 0.825 | 366 ms | 66.7 / 86.1 / 86.1 | 0.755 | 396 ms |
| `cross-encoder/ms-marco-MiniLM-L6-v2` | 22 M | 68.4 / 85.5 / 89.5 | 0.752 | 136 ms | 52.8 / 86.1 / 86.1 | 0.655 | 152 ms |
| `BAAI/bge-reranker-v2-m3` | 568 M | 65.8 / 90.8 / 96.1 | 0.754 | 509 ms | 58.3 / 75.0 / 91.7 | 0.670 | 522 ms |

The default is the best of the three on both, and the only one that beats not reranking at
all on httpx. The larger, multilingual model is not better here. On Django no reranker
improves on fusion's first place. The small model reads at most 512 tokens, so long
functions are cut.

## Answer benchmark

The same 76 questions, answered end to end: hybrid search picks up to eight sources, the
language model answers from them, the validator checks every citation.

```bash
uv run codesearch eval-answers benchmarks/httpx.toml --repo httpx
```

With `qwen2.5-coder:3b` ([full report](benchmarks/reports/httpx-answers.md), with every
answer that missed):

| | Result |
|---|---:|
| Citation accuracy: the answer cites a source known to answer the question | 88.2% |
| An expected source was among those shown to the model | 100.0% |
| Citations the model wrote that matched no source it was given | 0.0% |
| Model declined to answer | 0.0% |
| Time per answer (median, RTX 4050 laptop GPU) | 2.0 s |

How to read this:

- The target, set before the first run, was 80% citation accuracy and at most 5% invented
  citations. The first run scored 73.7% ([report](benchmarks/reports/httpx-answers-first-run.md)):
  the model abstained on 7 questions whose answer it had been shown, and gave 4 correct answers
  without citing. Two changes followed, both general rather than aimed at particular questions:
  the reminder at the end of the prompt no longer repeats the way out, and an answer without
  any citation is sent back once. That gave 84.2%
  ([report](benchmarks/reports/httpx-answers-second-run.md)).
- A third change came from the Django test, not from this benchmark. The instructions ended
  with a worked example, a sentence about a token being validated. Asked where Django checks
  its CSRF token, the model gave that sentence back as its answer; one answer in the 84.2%
  run turned out to end with it too. The example was replaced by the bare form of an answer,
  and a test now fails if the instructions name anything that could be repeated as a fact.
  88.2% is the result with that: three more questions right, none lost. It is the third run
  on the same 76 questions, so it says the change did no harm more than it measures a gain.
- Citation accuracy says the answer points at the right code. It does not check that the
  sentence written about that code is true: the leaked example passed it.
- All 9 misses cite a different source than expected, often a reasonable one: the module
  instead of the class in it, or the documentation instead of the implementation.
- Every question in the benchmark has an answer in the repository, so how the model behaves
  when there is none is not measured. After the prompt change it no longer abstained at all.

## Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest                  # unit tests, no services needed
uv run pytest -m integration   # needs `docker compose up -d`
```

The unit tests run without Docker, a GPU or a model download: they use Qdrant's
in-process mode and a deterministic hashing embedder. The same commands run in CI
(`.github/workflows/ci.yml`), which also builds the Docker image and starts it.
