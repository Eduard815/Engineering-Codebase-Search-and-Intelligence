import pytest

from codesearch.search.hybrid import RankedList, names_first, reciprocal_rank_fusion, rerank
from codesearch.search.reranker import LexicalReranker
from codesearch.search.service import SearchResult


def result(title: str, path: str = "mod.py", snippet: str = "code", start: int = 1) -> SearchResult:
    return SearchResult(
        path=path,
        start_line=start,
        end_line=start + 1,
        kind="function",
        title=title,
        score=0.0,
        snippet=snippet,
    )


def titles(results: list[SearchResult]) -> list[str]:
    return [r.title for r in results]


def test_a_result_in_several_lists_beats_one_that_tops_a_single_list() -> None:
    fused = reciprocal_rank_fusion(
        [
            RankedList("semantic", 1, [result("a"), result("both")]),
            RankedList("keyword", 1, [result("b"), result("both")]),
        ]
    )

    assert titles(fused) == ["both", "a", "b"]
    # By hand, with k = 60: twice rank 2 against once rank 1.
    assert fused[0].score == pytest.approx(2 / 62)
    assert fused[1].score == pytest.approx(1 / 61)


def test_weights_scale_a_lists_contribution() -> None:
    lists = [
        RankedList("semantic", 1, [result("from_semantic")]),
        RankedList("symbol", 4, [result("from_symbol")]),
    ]

    fused = reciprocal_rank_fusion(lists)

    assert titles(fused) == ["from_symbol", "from_semantic"]
    assert fused[0].score == pytest.approx(4 / 61)


def test_a_list_with_zero_weight_is_ignored() -> None:
    fused = reciprocal_rank_fusion(
        [RankedList("keyword", 1, [result("kept")]), RankedList("fuzzy", 0, [result("dropped")])]
    )

    assert titles(fused) == ["kept"]


def test_parts_of_one_symbol_count_once_and_do_not_push_others_down() -> None:
    fused = reciprocal_rank_fusion(
        [
            RankedList(
                "keyword",
                1,
                [result("big", start=1), result("big", start=40), result("small")],
            )
        ]
    )

    assert titles(fused) == ["big", "small"]
    assert fused[0].start_line == 1
    assert fused[1].score == pytest.approx(1 / 62)  # rank 2, not 3


def test_same_title_in_different_files_stays_separate() -> None:
    fused = reciprocal_rank_fusion(
        [RankedList("keyword", 1, [result("Install", "a.md"), result("Install", "b.md")])]
    )

    assert [(r.path, r.title) for r in fused] == [("a.md", "Install"), ("b.md", "Install")]


def test_the_first_list_supplies_the_snippet() -> None:
    fused = reciprocal_rank_fusion(
        [
            RankedList("semantic", 1, [result("f", snippet="def f():\n    return 1")]),
            RankedList("symbol", 4, [result("f", snippet="def f()")]),
        ]
    )

    assert fused[0].snippet == "def f():\n    return 1"


def test_empty_input() -> None:
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([RankedList("keyword", 1, [])]) == []


def test_rerank_reorders_by_the_rerankers_score() -> None:
    candidates = [
        result("unrelated", snippet="def close(self): ..."),
        result("relevant", snippet="def apply_discount(amount, coupon): ..."),
    ]

    reranked = rerank("apply discount coupon", candidates, LexicalReranker())

    assert titles(reranked) == ["relevant", "unrelated"]
    assert reranked[0].score == 1.0
    assert reranked[0].score > reranked[1].score


def test_reranker_reads_the_title_and_path_too() -> None:
    candidates = [result("pkg.other", snippet="x = 1"), result("pkg.pricing", snippet="x = 1")]

    reranked = rerank("pricing", candidates, LexicalReranker())

    assert titles(reranked) == ["pkg.pricing", "pkg.other"]


def scored(title: str, score: float, snippet: str = "signature") -> SearchResult:
    return SearchResult("mod.py", 1, 2, "function", title, score, snippet)


def test_a_name_lookup_puts_trusted_symbol_matches_before_the_fused_results() -> None:
    matches = [scored("Auth", 1.0), scored("Client.auth", 0.95), scored("AuthError", 0.75)]
    fused = [scored("Client.auth", 0.1, "def auth(self):\n    ..."), scored("docs", 0.09)]

    ordered = names_first("Auth", matches, fused)

    # The prefix match (0.75) is not trusted for a plain word; it is not in the
    # fused list either, so it is left out.
    assert titles(ordered) == ["Auth", "Client.auth", "docs"]
    # The fused entry is preferred, because it carries the code.
    assert ordered[1].snippet == "def auth(self):\n    ..."
    # Scores still read in descending order: symbol scores, then fused ones.
    assert [r.score for r in ordered] == [1.0, 0.95, 0.09]


def test_a_misspelled_code_name_trusts_close_matches() -> None:
    matches = [scored("raise_for_status", 0.5), scored("raise_error", 0.3)]
    fused = [scored("test_status", 0.1), scored("raise_for_status", 0.05)]

    ordered = names_first("raise_for_staus", matches, fused)

    assert titles(ordered) == ["raise_for_status", "test_status"]


def test_a_plain_word_does_not_trust_fuzzy_matches() -> None:
    matches = [scored("PROXY_AUTHENTICATION_REQUIRED", 0.35)]
    fused = [scored("docs about authentication", 0.1)]

    ordered = names_first("authentication", matches, fused)

    assert titles(ordered) == ["docs about authentication"]
