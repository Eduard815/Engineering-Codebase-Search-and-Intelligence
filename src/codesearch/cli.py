"""Command line: index a repository, search it, list what is indexed."""

import json
from datetime import date
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy import select

from codesearch.answering.llm import LLMError, create_chat_model
from codesearch.answering.router import QuestionRouter
from codesearch.answering.service import Answer, AnswerService
from codesearch.clients import get_qdrant
from codesearch.config import Settings, get_settings
from codesearch.db.models import Commit, File, Repository
from codesearch.db.session import get_session_factory
from codesearch.evaluation import answers
from codesearch.evaluation import graph as graph_accuracy
from codesearch.evaluation.benchmark import load_benchmark, unknown_sources
from codesearch.evaluation.report import render_markdown, to_data
from codesearch.evaluation.runner import DEFAULT_KS, Searcher, evaluate, expected_paths
from codesearch.graph.explain import explain_impact
from codesearch.graph.impact import DEFAULT_DEPTH, MAX_DEPTH, DependencyGraph
from codesearch.graph.store import find_symbols, rebuild_edges
from codesearch.history.github import GitHubClient, GitHubError
from codesearch.history.model import describe_reference, reference_url
from codesearch.history.search import changed_together, search_history, symbol_history
from codesearch.history.store import ingest_commits, ingest_issues
from codesearch.indexing import reconcile as reconciling
from codesearch.indexing import repositories
from codesearch.indexing.embedder import create_embedder
from codesearch.indexing.pipeline import index_repository
from codesearch.indexing.sync import sync_repository
from codesearch.indexing.vector_store import VectorStore
from codesearch.search.engine import SearchEngine
from codesearch.search.reranker import create_reranker
from codesearch.search.service import SearchMode

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)


def _vector_store() -> VectorStore:
    return VectorStore(get_qdrant(), get_settings().qdrant_collection)


def _history_store() -> VectorStore:
    return VectorStore(get_qdrant(), get_settings().qdrant_history_collection)


def _engine(settings: Settings) -> SearchEngine:
    return SearchEngine(_vector_store(), create_embedder(settings), create_reranker(settings))


@app.command()
def index(
    source: Annotated[str, typer.Argument(help="A local directory or a git URL.")],
    name: Annotated[
        str | None, typer.Option(help="Name to register it under; defaults to the last path part.")
    ] = None,
    ref: Annotated[
        str | None, typer.Option(help="Tag, branch or commit to check out (git URLs only).")
    ] = None,
) -> None:
    """Index a repository from scratch, replacing any previous index of it."""
    settings = get_settings()
    name = name or repositories.default_name(source)
    root = repositories.checkout(source, name, settings.repos_dir, ref)

    with get_session_factory()() as session:
        repository = repositories.register(session, name, source, root)
        typer.echo(f"Indexing {name} from {root} ...")
        embedder = create_embedder(settings)
        stats = index_repository(session, _vector_store(), embedder, repository)
        history = ingest_commits(
            session, _history_store(), embedder, repository, limit=settings.history_max_commits
        )
        session.commit()

    typer.echo(
        f"Indexed {stats.files} files in {stats.seconds:.1f}s: {stats.symbols} symbols, "
        f"{stats.imports} imports, {stats.references} references, {stats.edges} resolved "
        f"dependencies, {stats.chunks} chunks."
    )
    if history.commits:
        typer.echo(f"Read {history.commits} commits of history.")
    if stats.files_with_errors:
        typer.echo(f"{stats.files_with_errors} files had syntax errors and were parsed partially.")


@app.command()
def search(
    query: Annotated[str, typer.Argument(help="A symbol name or a question.")],
    repo: Annotated[str, typer.Option(help="Name of an indexed repository.")],
    mode: Annotated[SearchMode, typer.Option(help="How to search.")] = SearchMode.HYBRID,
    limit: Annotated[int, typer.Option(min=1, max=100)] = 5,
    rerank: Annotated[
        bool, typer.Option(help="Hybrid mode only: reorder results with the reranker.")
    ] = True,
) -> None:
    """Search an indexed repository and print where each result is."""
    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        results = _engine(get_settings()).search(
            session, repository.id, query, mode, limit, rerank=rerank
        )

    if not results:
        typer.echo("No results.")
    for result in results:
        typer.echo(
            f"{result.score:6.3f}  {result.path}:{result.start_line}-{result.end_line}"
            f"  {result.kind} {result.title}"
        )


@app.command()
def repos() -> None:
    """List the indexed repositories."""
    with get_session_factory()() as session:
        for repository in session.scalars(select(Repository).order_by(Repository.name)):
            commit = (repository.indexed_commit or "-")[:12]
            typer.echo(f"{repository.id:>3}  {repository.name}  {commit}  {repository.root_path}")


@app.command(name="eval")
def evaluate_benchmark(
    benchmark_file: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="Benchmark file (TOML).")
    ],
    repo: Annotated[str, typer.Option(help="Name of the indexed repository it is about.")],
    output: Annotated[
        Path | None, typer.Option(help="Report directory; defaults to `reports` beside the file.")
    ] = None,
    label: Annotated[
        str | None, typer.Option(help="Suffix for the report file name, e.g. `baseline`.")
    ] = None,
    history: Annotated[
        bool,
        typer.Option(help="The benchmark is about commits, pull requests and issues, not code."),
    ] = False,
) -> None:
    """Score every search mode on a benchmark and write a report."""
    settings = get_settings()
    benchmark = load_benchmark(benchmark_file)

    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        if repository.indexed_commit != benchmark.commit:
            typer.echo(
                f"The benchmark is written for commit {benchmark.commit}, but {repo!r} is indexed "
                f"at {repository.indexed_commit}. Index it again with --ref {benchmark.ref}.",
                err=True,
            )
            raise typer.Exit(1)
        unknown = unknown_sources(session, repository.id, benchmark)
        if unknown:
            typer.echo("Expected sources that do not exist in the index:", err=True)
            for entry in unknown:
                typer.echo(f"  {entry}", err=True)
            raise typer.Exit(1)

        repo_id = repository.id
        engine = _engine(settings)

        def searcher(mode: SearchMode, *, rerank: bool = True) -> Searcher:
            return lambda query, limit: engine.search(
                session, repo_id, query, mode, limit, rerank=rerank
            )

        embedder, reranker = create_embedder(settings), create_reranker(settings)

        def history_searcher(*, rerank: bool) -> Searcher:
            return lambda query, limit: search_history(
                _history_store(), embedder, reranker if rerank else None, repo_id, query, limit
            )

        history_searchers: dict[str, Searcher] = {
            "history": history_searcher(rerank=False),
            "history + rerank": history_searcher(rerank=True),
        }
        searchers: dict[str, Searcher] = {
            SearchMode.SYMBOL: searcher(SearchMode.SYMBOL),
            SearchMode.KEYWORD: searcher(SearchMode.KEYWORD),
            SearchMode.SEMANTIC: searcher(SearchMode.SEMANTIC),
            "hybrid": searcher(SearchMode.HYBRID, rerank=False),
            "hybrid + rerank": searcher(SearchMode.HYBRID, rerank=True),
        }
        reports = evaluate(
            benchmark,
            history_searchers if history else searchers,
            expected_paths(session, repo_id, benchmark),
        )

    details = {
        "Embedding model": settings.embedding_model,
        "Reranker": settings.reranker_model,
        "Date": date.today().isoformat(),
    }
    directory = output or benchmark_file.parent / "reports"
    directory.mkdir(parents=True, exist_ok=True)
    stem = benchmark_file.stem + (f"-{label}" if label else "")
    markdown = directory / f"{stem}.md"
    markdown.write_text(
        render_markdown(benchmark, reports, DEFAULT_KS, details), encoding="utf-8", newline="\n"
    )
    (directory / f"{stem}.json").write_text(
        json.dumps(to_data(benchmark, reports, details), indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    typer.echo(f"{len(benchmark.questions)} questions")
    header = "".join(f"{f'Recall@{k}':>11}" for k in DEFAULT_KS)
    typer.echo(f"{'mode':<17}{header}{'MRR':>8}")
    for report in reports:
        recalls = "".join(f"{report.overall.recall[k] * 100:>10.1f}%" for k in DEFAULT_KS)
        typer.echo(f"{report.mode:<17}{recalls}{report.overall.mrr:>8.3f}")
    typer.echo(f"Report: {markdown}")


def _answers(settings: Settings) -> AnswerService:
    return AnswerService(
        _engine(settings),
        create_chat_model(settings),
        max_sources=settings.answer_max_sources,
        max_context_chars=settings.answer_max_context_chars,
    )


@app.command()
def ask(
    question: Annotated[str, typer.Argument(help="A question about the repository.")],
    repo: Annotated[str, typer.Option(help="Name of an indexed repository.")],
) -> None:
    """Answer a question, citing the code the answer comes from."""
    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
            settings = get_settings()
            embedder, reranker = create_embedder(settings), create_reranker(settings)
            engine = SearchEngine(_vector_store(), embedder, reranker)
            answers_service = AnswerService(
                engine,
                create_chat_model(settings),
                max_sources=settings.answer_max_sources,
                max_context_chars=settings.answer_max_context_chars,
            )
            router = QuestionRouter(
                answers_service,
                create_chat_model(settings),
                max_sources=settings.answer_max_sources,
                max_context_chars=settings.answer_max_context_chars,
                history=lambda repo_id, query, limit: search_history(
                    _history_store(), embedder, reranker, repo_id, query, limit
                ),
            )
            answer = router.ask(session, repository.id, question)
        except (repositories.RepositoryNotFoundError, LLMError) as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error

    typer.echo(answer.text)
    if answer.citations:
        typer.echo("")
        for source in answer.citations:
            typer.echo(f"[{source.number}] {source.location}  {source.kind} {source.title}")
            link = reference_url(repository.source, source.path) if source.start_line == 0 else None
            if link:
                typer.echo(f"    {link}")
    if answer.rejected_citations:
        rejected = ", ".join(answer.rejected_citations)
        typer.echo(f"\nRemoved citations that matched no retrieved source: {rejected}", err=True)


@app.command(name="eval-answers")
def evaluate_answers(
    benchmark_file: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="Benchmark file (TOML).")
    ],
    repo: Annotated[str, typer.Option(help="Name of the indexed repository it is about.")],
    output: Annotated[
        Path | None, typer.Option(help="Report directory; defaults to `reports` beside the file.")
    ] = None,
    label: Annotated[str, typer.Option(help="Suffix for the report file name.")] = "answers",
) -> None:
    """Answer every benchmark question and measure how often the right code is cited."""
    settings = get_settings()
    benchmark = load_benchmark(benchmark_file)

    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        if repository.indexed_commit != benchmark.commit:
            typer.echo(
                f"The benchmark is written for commit {benchmark.commit}, but {repo!r} is indexed "
                f"at {repository.indexed_commit}. Index it again with --ref {benchmark.ref}.",
                err=True,
            )
            raise typer.Exit(1)

        repo_id = repository.id
        service = _answers(settings)
        try:
            with typer.progressbar(length=len(benchmark.questions), label="Answering") as bar:

                def ask_one(question: str) -> Answer:
                    answer = service.ask(session, repo_id, question)
                    bar.update(1)
                    return answer

                results = answers.run(benchmark, ask_one)
        except LLMError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error

    details = {
        "Language model": settings.llm_model,
        "Embedding model": settings.embedding_model,
        "Reranker": settings.reranker_model,
        "Sources per question": f"up to {settings.answer_max_sources}",
        "Date": date.today().isoformat(),
    }
    directory = output or benchmark_file.parent / "reports"
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"{benchmark_file.stem}-{label}"
    markdown = directory / f"{stem}.md"
    markdown.write_text(
        answers.render_markdown(benchmark, results, details), encoding="utf-8", newline="\n"
    )
    (directory / f"{stem}.json").write_text(
        json.dumps(answers.to_data(benchmark, results, details), indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    overall = answers.summarise(results)
    typer.echo(f"{overall.questions} questions, {overall.median_seconds:.1f} s per answer (median)")
    typer.echo(f"Citation accuracy:    {overall.citation_accuracy * 100:5.1f}%")
    typer.echo(f"Expected source shown:{overall.retrieval_ceiling * 100:5.1f}%")
    typer.echo(f"Abstained:            {overall.abstention_rate * 100:5.1f}%")
    typer.echo(f"Rejected citations:   {overall.rejected_citation_rate * 100:5.1f}%")
    if overall.failed:
        typer.echo(f"Failed model calls:   {overall.failed}")
    typer.echo(f"Report: {markdown}")


@app.command()
def impact(
    symbol: Annotated[str, typer.Argument(help="A name or qualified name.")],
    repo: Annotated[str, typer.Option(help="Name of an indexed repository.")],
    depth: Annotated[int, typer.Option(min=1, max=MAX_DEPTH, help="How many steps to follow.")] = (
        DEFAULT_DEPTH
    ),
    explain: Annotated[
        bool, typer.Option(help="Also have the language model say how it is used.")
    ] = False,
) -> None:
    """Show what depends on a symbol: what a change to it could affect."""
    settings = get_settings()
    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        matches = find_symbols(session, repository.id, symbol)
        if not matches:
            typer.echo(f"No symbol named {symbol!r} in {repo}.", err=True)
            raise typer.Exit(1)

        graph = DependencyGraph.load(session, repository.id)
        result = graph.impact(matches[0].id, depth)
        target = result.target
        typer.echo(
            f"{target.qualified_name}  ({target.kind}, "
            f"{target.path}:{target.start_line}-{target.end_line})"
        )
        for other in matches[1:]:
            typer.echo(f"  also named so: {other.qualified_name}")
        if not result.dependents:
            typer.echo("Nothing in the repository depends on it.")
        for distance in sorted({d.distance for d in result.dependents}):
            group = [d for d in result.dependents if d.distance == distance]
            label = "Direct dependents" if distance == 1 else f"Distance {distance}"
            typer.echo(f"\n{label} ({len(group)})")
            for d in group:
                test = "  [test]" if d.symbol.is_test else ""
                typer.echo(
                    f"  {d.kind:<8} {d.confidence:<8} {d.symbol.qualified_name}"
                    f"  {d.path}:{d.line}{test}"
                )

        together = changed_together(session, repository.id, target.path)
        if together:
            typer.echo(f"\nOften changed in the same commit as {target.path} (from history)")
            for item in together:
                typer.echo(f"  {item.together} of {item.commits} commits  {item.path}")

        if explain:
            try:
                answer = explain_impact(
                    session,
                    repository.id,
                    result,
                    create_chat_model(settings),
                    max_sources=settings.answer_max_sources,
                    max_context_chars=settings.answer_max_context_chars,
                )
            except LLMError as error:
                typer.echo(str(error), err=True)
                raise typer.Exit(1) from error
            if not answer.by_model:
                typer.echo("\n(From the dependency graph; the model added nothing usable.)")
            typer.echo(f"\n{answer.text}\n")
            for source in answer.citations:
                typer.echo(f"[{source.number}] {source.location}  {source.kind} {source.title}")


@app.command()
def resolve(
    repo: Annotated[str, typer.Option(help="Name of an indexed repository.")],
) -> None:
    """Rebuild the dependency graph of a repository from its stored imports and references."""
    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        count = rebuild_edges(session, repository.id)
        session.commit()
    typer.echo(f"{count} dependencies resolved in {repo}.")


@app.command()
def sync(
    repo: Annotated[str, typer.Option(help="Name of an indexed repository.")],
    ref: Annotated[
        str | None,
        typer.Option(help="Tag, branch or commit to move to (repositories cloned from a URL)."),
    ] = None,
    full: Annotated[bool, typer.Option(help="Rebuild everything instead of only what changed.")] = (
        False
    ),
    reparse: Annotated[
        bool,
        typer.Option(
            help="Parse every file again, keeping the vectors of text that did not change."
        ),
    ] = False,
) -> None:
    """Bring a repository's index up to date, redoing only the files that changed."""
    settings = get_settings()
    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        stats = sync_repository(
            session,
            _vector_store(),
            create_embedder(settings),
            repository,
            full=full,
            reparse=reparse,
            ref=ref,
            history_store=_history_store(),
            history_limit=settings.history_max_commits,
        )

    before = (stats.from_commit or "nothing")[:12]
    after = (stats.to_commit or "the working tree")[:12]
    typer.echo(f"{repo}: {before} -> {after} in {stats.seconds:.1f}s")
    typer.echo(
        f"Files: {stats.files_added} added, {stats.files_modified} modified, "
        f"{stats.files_deleted} deleted, {stats.files_unchanged} unchanged."
    )
    typer.echo(
        f"Chunks: {stats.chunks_embedded} embedded, {stats.chunks_reused} reused, "
        f"{stats.chunks_deleted} deleted. {stats.edges} resolved dependencies."
    )


@app.command()
def remove(
    repo: Annotated[str, typer.Option(help="Name of an indexed repository.")],
    keep_clone: Annotated[
        bool,
        typer.Option("--keep-clone", help="Leave the clone made for it on disk."),
    ] = False,
) -> None:
    """Delete a repository's index, and the clone if this tool made one.

    A directory that was indexed in place is never touched.
    """
    settings = get_settings()
    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        root = Path(repository.root_path)
        own_clone = repositories.is_own_clone(repository.source, root, settings.repos_dir)
        _vector_store().delete_repository(repository.id)
        _history_store().delete_repository(repository.id)
        # Files, symbols, chunks, edges, history and runs go with the repository row.
        session.delete(repository)
        session.commit()
    if own_clone and not keep_clone:
        repositories.delete_clone(root)
        typer.echo(f"Removed the index of {repo} and its clone at {root}.")
    else:
        typer.echo(f"Removed the index of {repo}. Its files are untouched: {root}")


@app.command(name="eval-graph")
def eval_graph(
    trace_file: Annotated[
        Path, typer.Argument(help="Calls recorded by benchmarks/graph/trace_calls.py.")
    ],
    repo: Annotated[str, typer.Option(help="Name of the indexed repository it is about.")],
    output: Annotated[Path, typer.Option(help="Report directory.")] = Path("benchmarks/reports"),
    tests: Annotated[
        str | None,
        typer.Option(help="Which tests the trace is of, to say so in the report."),
    ] = None,
) -> None:
    """Compare the dependency graph with the calls a run of the project's own tests recorded."""
    trace = graph_accuracy.load_trace(trace_file)
    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        accuracy = graph_accuracy.evaluate_graph(session, repository.id, trace)
        details = {
            "Repository": repository.source,
            "Commit": f"`{repository.indexed_commit}`",
            "Trace": f"{len(trace.codes)} pieces of code ran, {len(trace.calls)} distinct calls",
            **({"Tests run": tests} if tests else {}),
            "Date": date.today().isoformat(),
        }

    typer.echo(
        f"Recall: {accuracy.found} of {accuracy.observed} calls seen are in the graph"
        f" ({accuracy.recall:.1%})"
        if accuracy.recall is not None
        else "No call between two indexed symbols was seen."
    )
    typer.echo(
        f"{'confidence':<12}{'edges':>7}{'confirmed':>11}{'contradicted':>14}{'precision':>11}"
    )
    for name in graph_accuracy.CONFIDENCES:
        counts = accuracy.edges[name]
        precision = "n/a" if counts.precision is None else f"{counts.precision:.1%}"
        typer.echo(
            f"{name:<12}{counts.total:>7}{counts.confirmed:>11}{counts.contradicted:>14}{precision:>11}"
        )

    output.mkdir(parents=True, exist_ok=True)
    report = output / f"{repo}-graph.md"
    report.write_text(
        graph_accuracy.render_markdown(repo, accuracy, details), encoding="utf-8", newline="\n"
    )
    (output / f"{repo}-graph.json").write_text(
        json.dumps(graph_accuracy.to_data(accuracy, details), indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    typer.echo(f"Report: {report}")


@app.command()
def reconcile(
    repo: Annotated[
        str | None, typer.Option(help="Name of an indexed repository; all of them if omitted.")
    ] = None,
    fix: Annotated[
        bool, typer.Option("--fix", help="Repair what differs instead of only reporting it.")
    ] = False,
) -> None:
    """Compare what Postgres says is indexed with the vectors actually stored.

    The two can drift apart when a run is cut off part-way or a collection is
    lost. Reports vectors without a row and rows without a vector; with --fix
    deletes the first and computes the second again.
    """
    settings = get_settings()
    code, history = _vector_store(), _history_store()
    # Loads its model only when a vector has to be computed.
    embedder = create_embedder(settings)
    differences = 0
    with get_session_factory()() as session:
        try:
            found = (
                [repositories.get_by_name(session, repo)]
                if repo is not None
                else list(session.scalars(select(Repository).order_by(Repository.name)))
            )
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error

        for repository in found:
            for label, store, compare, repair in (
                ("code", code, reconciling.compare_code, reconciling.repair_code),
                (
                    "history",
                    history,
                    reconciling.compare_history,
                    reconciling.repair_history,
                ),
            ):
                difference = compare(session, store, repository.id)
                if difference.clean:
                    typer.echo(f"{repository.name}, {label}: in agreement.")
                    continue
                typer.echo(
                    f"{repository.name}, {label}: {len(difference.orphans)} vectors without a "
                    f"row, {difference.missing_count} rows without a vector."
                )
                if not fix:
                    differences += 1
                    continue
                done = repair(session, store, embedder, repository, difference)
                typer.echo(f"  Deleted {done.deleted} vectors, computed {done.embedded} again.")
                for origin, reason in done.unrepaired.items():
                    differences += 1
                    typer.echo(f"  Not repaired: {origin} ({reason}).")
                if done.unrepaired:
                    typer.echo(
                        f"  Run `codesearch sync --repo {repository.name} --full` to index "
                        "those again."
                    )

        if repo is None:
            for label, store in (("code", code), ("history", history)):
                for repo_id, count in reconciling.unowned(session, store).items():
                    typer.echo(
                        f"{label}: {count} vectors of repository {repo_id}, which no longer exists."
                    )
                    if fix:
                        store.delete_repository(repo_id)
                        typer.echo("  Deleted.")
                    else:
                        differences += 1
    if differences:
        if not fix:
            typer.echo("Run again with --fix to repair.")
        raise typer.Exit(1)


@app.command(name="fetch-history")
def fetch_history(
    repo: Annotated[str, typer.Option(help="Name of an indexed repository.")],
    github: Annotated[
        bool, typer.Option(help="Also read issues and pull requests from the GitHub API.")
    ] = False,
) -> None:
    """Read the repository's history: commits from git and, with --github, issues and pull requests.

    Only what is new since the last time is read. History opened after the
    indexed commit is left out: it is about code the index does not hold.
    """
    settings = get_settings()
    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        embedder = create_embedder(settings)
        store = _history_store()
        commits = ingest_commits(
            session, store, embedder, repository, limit=settings.history_max_commits
        )
        session.commit()
        typer.echo(f"{commits.commits} new commits.")

        if github:
            newest = session.scalar(
                select(Commit.authored_at)
                .where(Commit.repo_id == repository.id, Commit.sha == repository.indexed_commit)
                .limit(1)
            )
            client = GitHubClient(settings.github_api_url, settings.github_token)
            try:
                issues = ingest_issues(session, store, embedder, repository, client, until=newest)
            except GitHubError as error:
                session.rollback()
                typer.echo(str(error), err=True)
                raise typer.Exit(1) from error
            session.commit()
            typer.echo(
                f"{issues.issues} new issues, {issues.pull_requests} new pull requests, "
                f"{issues.documents_embedded} documents indexed."
            )


@app.command(name="search-history")
def search_history_command(
    query: Annotated[str, typer.Argument(help="What to look for in commits, PRs and issues.")],
    repo: Annotated[str, typer.Option(help="Name of an indexed repository.")],
    limit: Annotated[int, typer.Option(min=1, max=50)] = 5,
) -> None:
    """Search commits, pull requests and issues."""
    settings = get_settings()
    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        results = search_history(
            _history_store(),
            create_embedder(settings),
            create_reranker(settings),
            repository.id,
            query,
            limit,
        )
        source = repository.source

    if not results:
        typer.echo("No results. Has the history been read? See: codesearch fetch-history")
    for result in results:
        typer.echo(f"{result.score:6.3f}  {describe_reference(result.path)}  {result.title}")
        link = reference_url(source, result.path)
        if link:
            typer.echo(f"        {link}")


@app.command()
def log(
    symbol: Annotated[str, typer.Argument(help="A name or qualified name.")],
    repo: Annotated[str, typer.Option(help="Name of an indexed repository.")],
    limit: Annotated[int, typer.Option(min=1, max=100)] = 15,
) -> None:
    """Show the commits that changed a function or class, followed back through its history."""
    with get_session_factory()() as session:
        try:
            repository = repositories.get_by_name(session, repo)
        except repositories.RepositoryNotFoundError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
        matches = find_symbols(session, repository.id, symbol, limit=1)
        if not matches:
            typer.echo(f"No symbol named {symbol!r} in {repo}.", err=True)
            raise typer.Exit(1)
        found = matches[0]
        file = session.get(File, found.file_id)
        assert file is not None
        commits = symbol_history(
            session, repository, file.path, found.start_line, found.end_line, limit
        )

    typer.echo(f"{found.qualified_name}  ({file.path}:{found.start_line}-{found.end_line})")
    if not commits:
        typer.echo("No commits found. Is it a git repository, and has its history been read?")
    for commit in commits:
        typer.echo(f"  {commit.sha[:12]}  {commit.authored_at.date()}  {commit.subject}")
