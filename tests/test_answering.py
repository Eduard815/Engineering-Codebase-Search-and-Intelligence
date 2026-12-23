import json
import re
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from codesearch.answering.citations import REMOVED, check_citations
from codesearch.answering.context import Source, select_sources
from codesearch.answering.llm import LLMError, OpenAICompatibleChat
from codesearch.answering.prompt import (
    NOT_FOUND,
    SYSTEM_PROMPT,
    USE_SYSTEM_PROMPT,
    build_user_prompt,
)
from codesearch.answering.service import Answer, AnswerService
from codesearch.evaluation import answers
from codesearch.evaluation.benchmark import Benchmark, ExpectedSource, Question
from codesearch.search.service import SearchMode, SearchResult


def result(title: str, snippet: str = "code", path: str = "pkg/mod.py") -> SearchResult:
    return SearchResult(path, 10, 20, "function", title, 1.0, snippet)


def source(
    number: int, title: str, path: str = "pkg/mod.py", start: int = 10, end: int = 20
) -> Source:
    return Source(number, path, start, end, "function", title, "def f(): ...")


SOURCES = [source(1, "pkg.mod.first"), source(2, "pkg.mod.second", "pkg/other.py", 30, 45)]


# --- context -----------------------------------------------------------------


def test_sources_are_numbered_in_rank_order_up_to_the_limit() -> None:
    sources = select_sources([result("a"), result("b"), result("c")], limit=2, max_chars=1000)

    assert [(s.number, s.title) for s in sources] == [(1, "a"), (2, "b")]
    assert sources[0].location == "pkg/mod.py:10-20"


def test_a_result_that_does_not_fit_is_skipped_not_cut() -> None:
    results = [result("small", "x" * 40), result("huge", "x" * 500), result("fits", "x" * 50)]

    sources = select_sources(results, limit=5, max_chars=100)

    assert [s.title for s in sources] == ["small", "fits"]
    assert all(len(s.content) in (40, 50) for s in sources)


def test_the_first_result_is_kept_even_when_it_exceeds_the_budget() -> None:
    sources = select_sources([result("huge", "x" * 500)], limit=5, max_chars=100)

    assert [s.title for s in sources] == ["huge"]


def test_parts_of_the_same_symbol_are_shown_once() -> None:
    sources = select_sources([result("a"), result("a"), result("b")], limit=5, max_chars=1000)

    assert [(s.number, s.title) for s in sources] == [(1, "a"), (2, "b")]


# --- prompt ------------------------------------------------------------------


def test_prompt_shows_each_source_with_its_number_and_location() -> None:
    prompt = build_user_prompt("What does first do?", SOURCES)

    assert (
        '<source number="1" location="pkg/mod.py:10-20" kind="function" name="pkg.mod.first">'
        in prompt
    )
    assert '<source number="2" location="pkg/other.py:30-45"' in prompt
    # The question follows the sources, and the citation rule is repeated after it.
    assert "Question: What does first do?\n\nAnswer from the sources above only." in prompt
    assert prompt.endswith("like [1].")
    # The way out is offered once, in the instructions, not repeated at the very end.
    assert NOT_FOUND not in prompt
    assert NOT_FOUND in SYSTEM_PROMPT


@pytest.mark.parametrize("instructions", [SYSTEM_PROMPT, USE_SYSTEM_PROMPT])
def test_the_instructions_contain_nothing_that_could_be_repeated_as_a_fact(
    instructions: str,
) -> None:
    # An example answer naming `validate_token` came back as the answer to an
    # unrelated question about tokens. The instructions now show only the form.
    assert "`" not in instructions
    assert not re.search(r"\b\w+_\w+\b|\b[A-Z][a-z]+[A-Z]\w*", instructions)


# --- citations ---------------------------------------------------------------


def test_citations_of_given_sources_are_accepted() -> None:
    checked = check_citations("It validates the token [2] and then calls it [1][2].", SOURCES)

    assert [s.number for s in checked.cited] == [2, 1]  # in order of first mention
    assert checked.rejected == []
    assert checked.text == "It validates the token [2] and then calls it [1][2]."
    assert not checked.abstained


def test_a_citation_of_a_source_that_was_not_given_is_removed_and_reported() -> None:
    checked = check_citations("It retries three times [7]. It logs the error [1].", SOURCES)

    assert checked.text == "It retries three times. It logs the error [1]."
    assert [s.number for s in checked.cited] == [1]
    assert checked.rejected == ["[7]"]


def test_a_list_citation_keeps_only_its_valid_numbers() -> None:
    checked = check_citations("Both do it [1, 5, 2].", SOURCES)

    assert checked.text == "Both do it [1][2]."
    assert checked.rejected == ["[5]"]


def test_an_index_in_quoted_code_is_not_a_citation() -> None:
    checked = check_citations("It returns `parts[1]` or `handlers()[0]` [2].", SOURCES)

    assert checked.text == "It returns `parts[1]` or `handlers()[0]` [2]."
    assert [s.number for s in checked.cited] == [2]
    assert checked.rejected == []


def test_a_written_location_inside_a_given_source_counts_as_citing_it() -> None:
    checked = check_citations("See pkg/other.py:32-40 and pkg/mod.py:15.", SOURCES)

    assert [s.number for s in checked.cited] == [2, 1]
    assert checked.rejected == []
    assert checked.text == "See pkg/other.py:32-40 and pkg/mod.py:15."


@pytest.mark.parametrize(
    "location",
    [
        "pkg/unknown.py:1-5",  # a file the model was never shown
        "pkg/mod.py:50-60",  # the right file, lines outside the source
        "pkg/mod.py:15-25",  # runs past the end of the source
    ],
)
def test_a_written_location_outside_the_given_sources_is_removed(location: str) -> None:
    checked = check_citations(f"It is implemented in {location}.", SOURCES)

    assert checked.text == f"It is implemented in {REMOVED}."
    assert checked.rejected == [location]
    assert checked.cited == []


def test_a_location_the_system_itself_supplied_is_left_alone() -> None:
    answer = "`charge` calls it at shop/services/payment.py:26, and so does shop/other.py:3 [1]."

    checked = check_citations(answer, SOURCES, known_locations={("shop/services/payment.py", 26)})

    # Kept as written, but not counted as citing a source; the other one is unknown.
    assert "shop/services/payment.py:26" in checked.text
    assert checked.rejected == ["shop/other.py:3"]
    assert [source.number for source in checked.cited] == [1]


def test_abstaining_is_recognised() -> None:
    checked = check_citations(NOT_FOUND, SOURCES)

    assert checked.abstained
    assert checked.cited == []


def test_a_cited_answer_that_admits_a_gap_is_not_an_abstention() -> None:
    checked = check_citations(f"It signs the payload [1]. {NOT_FOUND}", SOURCES)

    assert not checked.abstained
    assert [s.number for s in checked.cited] == [1]


# --- service -----------------------------------------------------------------


class FakeEngine:
    def __init__(self, results: list[SearchResult]) -> None:
        self.results = results
        self.calls: list[tuple[str, SearchMode, int]] = []

    def search(
        self, session: Any, repo_id: int, query: str, mode: SearchMode, limit: int, **_: Any
    ) -> list[SearchResult]:
        self.calls.append((query, mode, limit))
        return self.results[:limit]


class ScriptedChat:
    """Replies with the given texts in turn, repeating the last one."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.prompts.append((system, user))
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


def service(engine: FakeEngine, chat: ScriptedChat) -> AnswerService:
    return AnswerService(engine, chat, max_sources=2, max_context_chars=1000)  # type: ignore[arg-type]


def test_ask_retrieves_with_hybrid_search_and_returns_checked_citations() -> None:
    engine = FakeEngine(
        [result("pkg.mod.first"), result("pkg.mod.second"), result("pkg.mod.third")]
    )
    chat = ScriptedChat("It does the first thing [1], not the fourth [4].")

    answer = service(engine, chat).ask(None, 1, "What does first do?")  # type: ignore[arg-type]

    assert engine.calls == [("What does first do?", SearchMode.HYBRID, 4)]
    assert [s.title for s in answer.sources] == ["pkg.mod.first", "pkg.mod.second"]
    assert chat.prompts[0][0] == SYSTEM_PROMPT
    assert "pkg.mod.third" not in chat.prompts[0][1]
    assert answer.text == "It does the first thing [1], not the fourth."
    assert [s.title for s in answer.citations] == ["pkg.mod.first"]
    assert answer.rejected_citations == ["[4]"]
    assert answer.grounded


def test_ask_without_any_search_result_abstains_without_calling_the_model() -> None:
    chat = ScriptedChat("should not be used")

    answer = service(FakeEngine([]), chat).ask(None, 1, "anything")  # type: ignore[arg-type]

    assert answer.abstained and not answer.grounded
    assert answer.text == NOT_FOUND
    assert chat.prompts == []


def test_an_answer_without_a_valid_citation_is_not_grounded() -> None:
    engine = FakeEngine([result("pkg.mod.first")])

    answer = service(engine, ScriptedChat("It just works.")).ask(None, 1, "how?")  # type: ignore[arg-type]

    assert not answer.abstained
    assert not answer.grounded


# --- model client ------------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        self.server.requests.append(  # type: ignore[attr-defined]
            (self.path, self.headers.get("Authorization"), json.loads(self.rfile.read(length)))
        )
        status, body = self.server.reply  # type: ignore[attr-defined]
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *args: Any) -> None:  # keep test output quiet
        pass


@pytest.fixture
def model_server() -> Iterator[HTTPServer]:
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    server.requests = []  # type: ignore[attr-defined]
    server.reply = (200, {"choices": [{"message": {"content": "hello"}}]})  # type: ignore[attr-defined]
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    )
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def chat_for(server: HTTPServer, api_key: str | None = None) -> OpenAICompatibleChat:
    return OpenAICompatibleChat(
        f"http://127.0.0.1:{server.server_port}/v1/",
        "test-model",
        api_key=api_key,
        timeout=5,
        max_tokens=50,
    )


def test_chat_sends_an_openai_style_request_and_returns_the_text(model_server: HTTPServer) -> None:
    reply = chat_for(model_server, api_key="secret").complete("be brief", "hi")

    assert reply == "hello"
    path, authorization, body = model_server.requests[0]  # type: ignore[attr-defined]
    assert path == "/v1/chat/completions"
    assert authorization == "Bearer secret"
    assert body == {
        "model": "test-model",
        "messages": [
            {"role": "system", "content": "be brief"},
            {"role": "user", "content": "hi"},
        ],
        "temperature": 0,
        "max_tokens": 50,
        "stream": False,
    }


def test_chat_without_a_key_sends_no_authorization(model_server: HTTPServer) -> None:
    chat_for(model_server).complete("s", "u")

    assert model_server.requests[0][1] is None  # type: ignore[attr-defined]


def test_chat_reports_an_error_status_with_its_body(model_server: HTTPServer) -> None:
    model_server.reply = (404, {"error": "model 'test-model' not found"})  # type: ignore[attr-defined]

    with pytest.raises(LLMError, match="answered 404.*not found"):
        chat_for(model_server).complete("s", "u")


def test_chat_reports_an_unexpected_reply(model_server: HTTPServer) -> None:
    model_server.reply = (200, {"choices": []})  # type: ignore[attr-defined]

    with pytest.raises(LLMError, match="unexpected reply"):
        chat_for(model_server).complete("s", "u")


def test_chat_says_how_to_start_the_model_when_it_cannot_connect() -> None:
    chat = OpenAICompatibleChat(
        "http://127.0.0.1:9/v1", "m", api_key=None, timeout=0.5, max_tokens=10
    )

    with pytest.raises(LLMError, match="cannot reach the language model.*docker compose up"):
        chat.complete("s", "u")


# --- answer metrics ----------------------------------------------------------


def answer_citing(*cited: Source, shown: list[Source] = SOURCES, abstained: bool = False) -> Answer:
    return Answer("q", "text", list(cited), shown, [], abstained)


def test_answer_metrics_by_hand() -> None:
    question = Question("a", "concept", "q", (ExpectedSource.parse("pkg.mod.second"),))
    results = [
        # cites the expected source
        answers.AnswerResult(question, answer_citing(SOURCES[1], SOURCES[0]), 2.0),
        # shown the expected source but cites another; one invented citation
        answers.AnswerResult(
            question, Answer("q", "t", [SOURCES[0]], SOURCES, ["[9]"], False), 4.0
        ),
        # expected source never retrieved; the model abstains
        answers.AnswerResult(question, answer_citing(shown=[SOURCES[0]], abstained=True), 6.0),
    ]

    metrics = answers.summarise(results)

    assert metrics.questions == 3
    assert metrics.citation_accuracy == pytest.approx(1 / 3)
    assert metrics.retrieval_ceiling == pytest.approx(2 / 3)
    assert metrics.abstention_rate == pytest.approx(1 / 3)
    assert metrics.rejected_citation_rate == pytest.approx(1 / 4)  # 3 accepted, 1 rejected
    assert metrics.median_seconds == 4.0


def test_answer_report_explains_each_failure() -> None:
    benchmark = Benchmark("repo", "1.0", "abc", ())
    expected = (ExpectedSource.parse("pkg.mod.second"),)
    results = [
        answers.AnswerResult(
            Question("ok", "concept", "q1", expected), answer_citing(SOURCES[1]), 1
        ),
        answers.AnswerResult(
            Question("ignored", "concept", "q2", expected), answer_citing(SOURCES[0]), 1
        ),
        answers.AnswerResult(
            Question("missing", "named", "q3", expected), answer_citing(shown=[SOURCES[0]]), 1
        ),
    ]

    markdown = answers.render_markdown(benchmark, results, {"Language model": "m"})
    data = answers.to_data(benchmark, results, {"Language model": "m"})

    assert "| **All** | 3 | 33.3% | 66.7% | 0.0% | 0.0% | 0 | 1.0 s |" in markdown
    assert "| concept | 2 | 50.0% | 100.0% |" in markdown
    assert "## Answers that do not cite an expected source (2)" in markdown
    assert "**ignored** (the expected source was shown but not cited)" in markdown
    assert "**missing** (the expected source was not retrieved)" in markdown
    assert "**ok**" not in markdown
    assert data["overall"]["citation_accuracy"] == pytest.approx(1 / 3)
    assert data["answers"]["ok"]["cited"] == ["pkg/other.py:30-45 pkg.mod.second"]


def test_one_failed_model_call_is_recorded_and_the_run_continues() -> None:
    questions = tuple(
        Question(id, "concept", id, (ExpectedSource.parse("pkg.mod.first"),))
        for id in ("a", "b", "c")
    )

    def ask(question: str) -> Answer:
        if question == "b":
            raise LLMError("timed out")
        return answer_citing(SOURCES[0])

    results = answers.run(Benchmark("repo", "1.0", "abc", questions), ask)
    metrics = answers.summarise(results)

    assert [r.error for r in results] == [None, "timed out", None]
    assert metrics.failed == 1
    assert metrics.citation_accuracy == pytest.approx(2 / 3)  # a failed call counts as wrong
    assert "**b** (the model call failed)" in answers.render_markdown(
        Benchmark("repo", "1.0", "abc", questions), results, {}
    )


def test_repeated_failures_stop_the_run() -> None:
    questions = tuple(
        Question(str(n), "concept", str(n), (ExpectedSource.parse("x"),)) for n in range(10)
    )
    calls: list[str] = []

    def ask(question: str) -> Answer:
        calls.append(question)
        raise LLMError("cannot reach the language model")

    with pytest.raises(LLMError):
        answers.run(Benchmark("repo", "1.0", "abc", questions), ask)

    assert calls == ["0", "1", "2"]  # gave up after three in a row


def test_a_bare_name_is_searched_as_typed_but_asked_as_a_question() -> None:
    engine = FakeEngine([result("pkg.mod.first")])
    chat = ScriptedChat("It is the first thing [1].")

    answer = service(engine, chat).ask(None, 1, "AsyncClient")  # type: ignore[arg-type]

    assert engine.calls[0][0] == "AsyncClient"
    assert "Question: What is `AsyncClient` and what does it do?" in chat.prompts[0][1]
    assert answer.question == "AsyncClient"


def test_an_uncited_answer_is_sent_back_once_for_citations() -> None:
    engine = FakeEngine([result("pkg.mod.first")])
    chat = ScriptedChat("It does the first thing.", "It does the first thing [1].")

    answer = service(engine, chat).ask(None, 1, "What does first do?")  # type: ignore[arg-type]

    assert len(chat.prompts) == 2
    assert "Your previous answer cited no source:\n\nIt does the first thing." in chat.prompts[1][1]
    assert answer.text == "It does the first thing [1]."
    assert answer.grounded


def test_the_first_answer_is_kept_when_the_second_cites_nothing_either() -> None:
    engine = FakeEngine([result("pkg.mod.first")])
    chat = ScriptedChat("It does the first thing.", "Still no citation.")

    answer = service(engine, chat).ask(None, 1, "What does first do?")  # type: ignore[arg-type]

    assert len(chat.prompts) == 2
    assert answer.text == "It does the first thing."
    assert not answer.grounded


def test_an_abstention_is_not_sent_back() -> None:
    engine = FakeEngine([result("pkg.mod.first")])
    chat = ScriptedChat(NOT_FOUND)

    answer = service(engine, chat).ask(None, 1, "What does first do?")  # type: ignore[arg-type]

    assert len(chat.prompts) == 1
    assert answer.abstained
