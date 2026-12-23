from pathlib import Path

import pytest

from codesearch.answering.context import Source
from codesearch.answering.prompt import NOT_SHOWN, build_use_prompt
from codesearch.graph.explain import _around, impact_subjects, summarise, usable_sentence
from codesearch.graph.impact import Dependent, GraphSymbol
from codesearch.graph.model import Confidence, EdgeKind, weakest
from tests.graph_support import Resolved, resolve_directory, resolve_sources


@pytest.fixture(scope="module")
def sample() -> Resolved:
    return resolve_directory(Path(__file__).parent / "fixtures" / "sample_repo")


def summary(dependents: list[Dependent]) -> list[tuple[int, str, str, str]]:
    return [
        (d.distance, d.symbol.qualified_name, str(d.kind), str(d.confidence)) for d in dependents
    ]


def test_impact_follows_callers_step_by_step(sample: Resolved) -> None:
    graph = sample.graph()

    impact = graph.impact(sample.id_of("shop.services.pricing.apply_discount"), depth=3)

    assert impact.target.qualified_name == "shop.services.pricing.apply_discount"
    found = summary(impact.dependents)
    # apply_discount <- calculate_price <- PaymentService.charge <- checkout
    assert (1, "shop.services.pricing.calculate_price", "call", "exact") in found
    assert (2, "shop.services.payment.PaymentService.charge", "call", "import") in found
    # checkout calls `service.charge(...)` on the PaymentService it has just made.
    assert (3, "shop.api.checkout", "call", "import") in found
    assert [d.distance for d in impact.dependents] == sorted(d.distance for d in impact.dependents)


def test_depth_limits_how_far_the_walk_goes(sample: Resolved) -> None:
    graph = sample.graph()
    target = sample.id_of("shop.services.pricing.apply_discount")

    assert summary(graph.impact(target, depth=1).dependents) == [
        (1, "shop.services.pricing.calculate_price", "call", "exact")
    ]


def test_each_dependent_says_where_the_dependency_is_written(sample: Resolved) -> None:
    graph = sample.graph()

    impact = graph.impact(sample.id_of("shop.services.pricing.calculate_price"), depth=1)

    charge = next(d for d in impact.dependents if d.symbol.qualified_name.endswith(".charge"))
    assert (charge.path, charge.line) == ("shop/services/payment.py", 26)
    assert charge.via.qualified_name == "shop.services.pricing.calculate_price"
    # A real use is listed before a bare import of the same confidence.
    kinds = [str(d.kind) for d in impact.dependents]
    assert kinds.index("call") < kinds.index("import")


def test_impact_of_a_class_covers_its_methods(sample: Resolved) -> None:
    graph = sample.graph()

    impact = graph.impact(sample.id_of("shop.services.payment.PaymentService"), depth=1)

    assert [s.qualified_name for s in impact.scope] == [
        "shop.services.payment.PaymentService",
        "shop.services.payment.PaymentService.__init__",
        "shop.services.payment.PaymentService.charge",
        "shop.services.payment.PaymentService.supported_currencies",
    ]
    names = {d.symbol.qualified_name for d in impact.dependents}
    # checkout creates one and calls charge; the package and the api module import it.
    assert {"shop.api.checkout", "shop.api", "shop"} <= names
    # Calls between the class's own methods are not dependents of the class.
    assert not any(name.startswith("shop.services.payment.PaymentService") for name in names)


def test_changing_a_base_class_reaches_subclasses_and_their_callers(sample: Resolved) -> None:
    graph = sample.graph()

    impact = graph.impact(sample.id_of("shop.services.base.BaseService"), depth=2)

    found = summary(impact.dependents)
    assert (1, "shop.services.payment.PaymentService", "inherit", "import") in found
    assert (1, "shop.services.payment.PaymentService.charge", "call", "import") in found  # audit()
    assert any(distance == 2 and name == "shop.api.checkout" for distance, name, _, _ in found)


def test_something_nobody_uses_has_no_dependents(sample: Resolved) -> None:
    graph = sample.graph()

    impact = graph.impact(sample.id_of("shop.api.make_app"), depth=3)

    assert impact.dependents == []


def test_dependencies_are_the_other_direction(sample: Resolved) -> None:
    graph = sample.graph()

    used = graph.dependencies(sample.id_of("shop.services.payment.PaymentService.charge"))

    assert {d.symbol.qualified_name for d in used} == {
        "shop.services.pricing.calculate_price",
        "shop.services.base.BaseService.audit",
        "shop.services.payment.PaymentError",
        "shop.services.payment.Gateway.submit",
    }


def test_test_code_is_recognised() -> None:
    def symbol(path: str) -> GraphSymbol:
        return GraphSymbol(1, "function", "f", path, 1, 2, None)

    assert symbol("tests/client/test_auth.py").is_test
    assert symbol("pkg/tests/helpers.py").is_test
    assert symbol("pkg/test_models.py").is_test
    assert symbol("conftest.py").is_test
    assert not symbol("pkg/testing_utils.py").is_test
    assert not symbol("httpx/_client.py").is_test


def test_a_path_is_as_sure_as_its_weakest_link() -> None:
    assert weakest(Confidence.EXACT, Confidence.IMPORT) == Confidence.IMPORT
    assert weakest(Confidence.NAME, Confidence.EXACT) == Confidence.NAME
    assert weakest(Confidence.EXACT, Confidence.EXACT) == Confidence.EXACT


def test_impact_marks_tests_and_ranks_surer_paths_first() -> None:
    resolved = resolve_sources(
        {
            "lib.py": "def target(): ...\n",
            "app.py": "from lib import target\n\ndef run():\n    target()\n",
            "tests/test_lib.py": "from lib import target\n\ndef test_it():\n    target()\n",
        }
    )

    impact = resolved.graph().impact(resolved.id_of("lib.target"), depth=1)

    by_name = {d.symbol.qualified_name: d for d in impact.dependents}
    # No tests/__init__.py, so the module is `test_lib`; the path still marks it as a test.
    assert by_name["test_lib.test_it"].symbol.is_test
    assert not by_name["app.run"].symbol.is_test
    # Code in use comes before the tests that would only notice.
    assert [d.symbol.qualified_name for d in impact.dependents if d.kind == EdgeKind.CALL] == [
        "app.run",
        "test_lib.test_it",
    ]


@pytest.mark.parametrize(
    ("question", "subjects"),
    [
        ("What could break if I modify calculate_price?", ["calculate_price", "What"]),
        ("Who calls validate_access_token?", ["validate_access_token", "Who"]),
        ("What uses PaymentService?", ["PaymentService", "What"]),
        ("Where is `Timeout` used?", ["Timeout", "Where"]),
        ("Which components depend on the Client class?", ["Which", "Client"]),
        ("What is affected by changing httpx._config.Timeout?", ["httpx._config.Timeout", "What"]),
    ],
)
def test_questions_about_dependents_are_recognised(question: str, subjects: list[str]) -> None:
    assert impact_subjects(question) == subjects


@pytest.mark.parametrize(
    "question",
    [
        "What does calculate_price do?",
        "Where is PaymentService defined?",
        "How is the access token validated?",
        "calculate_price",
    ],
)
def test_other_questions_are_left_to_search(question: str) -> None:
    assert impact_subjects(question) == []


def test_edge_kinds_have_a_verb() -> None:
    from codesearch.graph.explain import _VERBS

    assert set(_VERBS) == set(EdgeKind)


def test_the_summary_without_the_model_names_dependents_nearest_first() -> None:
    resolved = resolve_sources(
        {
            "lib.py": "def target(): ...\n",
            "app.py": "from lib import target\n\ndef run():\n    target()\n",
            "cli.py": "from app import run\n\ndef main():\n    run()\n",
            "tests/test_lib.py": "from lib import target\n\ndef test_it():\n    target()\n",
        }
    )
    impact = resolved.graph().impact(resolved.id_of("lib.target"), depth=2)

    text = summarise(impact, {resolved.id_of("app.run"): 2, resolved.id_of("cli.main"): 3})

    assert text.startswith("`lib.target` is used directly by `app.run` [2]")
    # What depends on it only through something else comes second, and tests last.
    assert text.index("`app.run` [2]") < text.index("Through those") < text.index("`cli.main` [3]")
    assert text.index("`cli.main` [3]") < text.index("In the tests")
    assert "`test_lib.test_it`" in text.split("In the tests")[1]


def test_the_summary_says_so_when_nothing_depends_on_it(sample: Resolved) -> None:
    impact = sample.graph().impact(sample.id_of("shop.api.make_app"), depth=3)

    assert summarise(impact, {}) == (
        "Static analysis found nothing in the repository that depends on `shop.api.make_app`."
    )


# --- one sentence from the model about one dependent --------------------------------

CHARGE = """\
def charge(self, order):
    total = calculate_price(order, self.discount)
    return self.gateway.submit(total)"""


def sentence(reply: str, target: str = "calculate_price") -> str | None:
    return usable_sentence(reply, target, CHARGE + " shop.services.payment.PaymentService.charge")


def test_a_sentence_about_what_the_code_does_is_kept() -> None:
    reply = "`charge` passes the order and `self.discount` to `calculate_price` to get the total."

    assert sentence(reply) == reply
    # Only the first sentence was asked for, and the citation is not the model's to give.
    assert sentence(reply + " This is important for billing [3].") == reply
    assert sentence("- " + reply[:-1] + " [2].") == reply


@pytest.mark.parametrize(
    "reply",
    [
        NOT_SHOWN,
        "",
        "`charge` submits the total to the gateway.",
        "Changing `calculate_price` could break `charge`, which relies on its result.",
        "`charge` calls `calculate_price` and then `apply_discount` on the result.",
        "`charge` hands the order to `calculate_price` through the PricingEngine.",
        "`charge` calls `calculate_price` " + "and uses the total " * 20 + "for the gateway.",
    ],
    ids=[
        "says the code does not show it",
        "says nothing",
        "is about something else",
        "says what might happen",
        "names a function the code does not have",
        "names a class the code does not have",
        "goes on and on",
    ],
)
def test_a_sentence_that_cannot_be_shown_is_dropped(reply: str) -> None:
    assert sentence(reply) is None


def test_a_long_function_is_shown_around_the_line_in_question() -> None:
    lines = ["def long(order):", *(f"    step_{n}(order)" for n in range(1, 100))]
    source = Source(2, "app.py", 10, 109, "function", "app.long", "\n".join(lines))

    code, written = _around(source, 70)

    assert written == "step_60(order)"
    shown = code.split("\n")
    # The line that defines it, a gap, the lines around, a gap.
    assert shown[:2] == ["def long(order):", "    ..."] and shown[-1] == "    ..."
    assert "    step_35(order)" in shown and "    step_85(order)" in shown
    assert "    step_34(order)" not in shown and "    step_86(order)" not in shown

    # A source whose lines cannot be counted is shown whole, and no line is quoted.
    headed = Source(2, "app.py", 10, 109, "function", "app.long", "# app.long\n" + "\n".join(lines))
    assert _around(headed, 70) == (headed.content, None)


def test_the_question_quotes_the_line_and_the_definition() -> None:
    prompt = build_use_prompt(
        "shop.services.payment.PaymentService.charge",
        "shop.services.pricing.calculate_price",
        "calls",
        CHARGE,
        line=26,
        written="total = calculate_price(order, self.discount)",
        signature="def calculate_price(order, discount=None)",
    )

    assert prompt.startswith(
        '<code name="shop.services.payment.PaymentService.charge">\ndef charge'
    )
    assert (
        "`shop.services.payment.PaymentService.charge` calls "
        "`shop.services.pricing.calculate_price` on line 26:\n\n"
        "    total = calculate_price(order, self.discount)\n"
    ) in prompt
    assert "is defined as `def calculate_price(order, discount=None)`." in prompt
    assert prompt.endswith("In one sentence, how does `charge` use `calculate_price`?")
