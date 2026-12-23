from pathlib import Path

import pytest

from codesearch.evaluation.benchmark import (
    Benchmark,
    BenchmarkError,
    ExpectedSource,
    Question,
    load_benchmark,
)
from codesearch.evaluation.metrics import first_match, summarise
from codesearch.evaluation.report import render_markdown, to_data
from codesearch.evaluation.runner import evaluate
from codesearch.search.service import SearchResult

BENCHMARKS = Path(__file__).parent.parent / "benchmarks"


def result(path: str, title: str) -> SearchResult:
    return SearchResult(
        path=path, start_line=1, end_line=2, kind="function", title=title, score=1.0, snippet=""
    )


def question(id: str, category: str, *expected: str) -> Question:
    return Question(
        id=id,
        category=category,
        question=f"question {id}",
        expected=tuple(ExpectedSource.parse(text) for text in expected),
    )


def benchmark_of(*questions: Question) -> Benchmark:
    return Benchmark(repository="repo", ref="1.0", commit="abc", questions=questions)


def test_first_match_is_one_based_and_none_when_nothing_matches() -> None:
    assert first_match([False, False, True, True]) == 3
    assert first_match([True]) == 1
    assert first_match([False, False]) is None
    assert first_match([]) is None


def test_summarise_by_hand() -> None:
    # Four questions: found at rank 1, at rank 3, at rank 10, and not found.
    metrics = summarise([1, 3, 10, None], [1, 1, 2, None], ks=(1, 5, 10))

    assert metrics.questions == 4
    assert metrics.recall == {1: 0.25, 5: 0.5, 10: 0.75}
    assert metrics.mrr == pytest.approx((1 + 1 / 3 + 1 / 10 + 0) / 4)
    assert metrics.file_recall == {1: 0.5, 5: 0.75, 10: 0.75}


def test_summarise_without_questions() -> None:
    metrics = summarise([], [], ks=(1, 5))

    assert (metrics.questions, metrics.mrr, metrics.recall) == (0, 0.0, {1: 0.0, 5: 0.0})


def test_expected_source_matches_on_title_and_optionally_on_path() -> None:
    symbol = ExpectedSource.parse("pkg.mod.func")
    section = ExpectedSource.parse("docs/guide.md::Guide > Install")

    assert symbol.matches("pkg/mod.py", "pkg.mod.func")
    assert not symbol.matches("pkg/mod.py", "pkg.mod.func2")
    assert section.matches("docs/guide.md", "Guide > Install")
    assert not section.matches("README.md", "Guide > Install")
    assert str(section) == "docs/guide.md::Guide > Install"


def test_evaluate_scores_each_mode_overall_and_by_category() -> None:
    benchmark = benchmark_of(
        question("a", "identifier", "pkg.mod.func"),
        question("b", "concept", "pkg.mod.other", "pkg.mod.either"),
        question("c", "concept", "docs/guide.md::Install"),
    )
    paths = {"a": {"pkg/mod.py"}, "b": {"pkg/mod.py"}, "c": {"docs/guide.md"}}
    answers = {
        "question a": [result("pkg/mod.py", "pkg.mod.func")],
        "question b": [result("pkg/mod.py", "pkg.mod"), result("pkg/mod.py", "pkg.mod.either")],
        "question c": [result("README.md", "Install")],
    }
    limits: list[int] = []

    def perfect_for_ab(query: str, limit: int) -> list[SearchResult]:
        limits.append(limit)
        return answers[query]

    [report] = evaluate(benchmark, {"keyword": perfect_for_ab}, paths, ks=(1, 5))

    assert set(limits) == {5}  # asks for as many results as the largest K
    assert [(r.question.id, r.rank, r.file_rank) for r in report.results] == [
        ("a", 1, 1),
        ("b", 2, 1),
        ("c", None, None),  # same heading, wrong file
    ]
    assert report.overall.recall == {1: pytest.approx(1 / 3), 5: pytest.approx(2 / 3)}
    assert report.overall.mrr == pytest.approx((1 + 0.5 + 0) / 3)
    assert report.by_category["identifier"].recall == {1: 1.0, 5: 1.0}
    assert report.by_category["concept"].recall == {1: 0.0, 5: 0.5}
    assert report.by_category["concept"].file_recall == {1: 0.5, 5: 0.5}


def test_report_shows_numbers_and_lists_misses() -> None:
    benchmark = benchmark_of(question("a", "identifier", "pkg.mod.func"))
    reports = evaluate(
        benchmark,
        {
            "symbol": lambda query, limit: [result("pkg/mod.py", "pkg.mod.func")],
            "keyword": lambda query, limit: [result("pkg/x.py", "pkg.x.wrong")],
        },
        {"a": {"pkg/mod.py"}},
        ks=(1, 5),
    )

    markdown = render_markdown(benchmark, reports, (1, 5), {"Embedding model": "m"})
    data = to_data(benchmark, reports, {"Embedding model": "m"})

    assert "| symbol | 100.0% | 100.0% | 1.000 | 100.0% | 0 ms |" in markdown
    assert "| keyword | 0.0% | 0.0% | 0.000 | 0.0% | 0 ms |" in markdown
    assert "## Recall@1 by category" in markdown
    assert "## Recall@5 by category" in markdown
    assert "| identifier | 1 | 100.0% | 0.0% |" in markdown
    assert "## Misses: keyword (1 of 1)" in markdown
    assert "expected: `pkg.mod.func`" in markdown
    assert "got: `pkg.x.wrong`" in markdown
    assert "## Misses: symbol (0 of 1)" in markdown
    assert data["modes"]["keyword"]["questions"]["a"]["rank"] is None
    assert data["modes"]["symbol"]["overall"]["recall"] == {"1": 1.0, "5": 1.0}


def write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "bench.toml"
    path.write_text(body, encoding="utf-8")
    return path


HEADER = 'repository = "r"\nref = "1"\ncommit = "c"\n'


def test_load_rejects_duplicate_ids(tmp_path: Path) -> None:
    entry = '[[questions]]\nid = "a"\ncategory = "c"\nquestion = "q"\nexpected = ["x"]\n'

    with pytest.raises(BenchmarkError, match="duplicate question ids: a"):
        load_benchmark(write(tmp_path, HEADER + entry + entry))


def test_load_rejects_missing_fields_and_empty_expectations(tmp_path: Path) -> None:
    with pytest.raises(BenchmarkError, match="missing field 'category'"):
        load_benchmark(
            write(tmp_path, HEADER + '[[questions]]\nid = "a"\nquestion = "q"\nexpected = ["x"]\n')
        )
    with pytest.raises(BenchmarkError, match="no expected source: a"):
        load_benchmark(
            write(
                tmp_path,
                HEADER + '[[questions]]\nid = "a"\ncategory = "c"\nquestion = "q"\nexpected = []\n',
            )
        )


def test_the_httpx_benchmark_file_is_well_formed() -> None:
    benchmark = load_benchmark(BENCHMARKS / "httpx.toml")

    assert 50 <= len(benchmark.questions) <= 80
    assert len(benchmark.commit) == 40
    assert {q.category for q in benchmark.questions} == {
        "identifier",
        "named",
        "concept",
        "hard",
        "docs",
    }
    # Documentation answers are addressed by file, since headings repeat across files.
    assert all(
        source.path is not None
        for q in benchmark.questions
        if q.category == "docs"
        for source in q.expected
    )


def test_history_is_expected_by_reference_whatever_its_title() -> None:
    pull = ExpectedSource.parse("pull:7")
    commit = ExpectedSource.parse("commit:" + "a" * 40)

    assert pull.is_history and commit.is_history
    assert pull.matches("pull:7", "Fix timeouts")
    assert pull.matches("pull:7", "Fix timeouts, renamed since")
    assert not pull.matches("pull:8", "Fix timeouts")
    assert not pull.matches("issue:7", "Fix timeouts")
    assert str(pull) == "pull:7"
    assert not ExpectedSource.parse("pkg.mod.func").is_history


def test_the_httpx_history_benchmark_file_is_well_formed() -> None:
    benchmark = load_benchmark(BENCHMARKS / "httpx-history.toml")

    assert len(benchmark.questions) == 15
    for question in benchmark.questions:
        references = [str(source) for source in question.expected]
        # Each question is answered by a pull request and the commit it merged as.
        assert all(source.is_history for source in question.expected), question.id
        assert any(r.startswith("pull:") for r in references), question.id
        assert any(r.startswith("commit:") and len(r) == len("commit:") + 40 for r in references)
