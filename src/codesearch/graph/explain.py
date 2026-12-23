"""Put an impact analysis into words: the graph supplies the facts, the model the prose."""

import re
from collections.abc import Sequence
from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from codesearch.answering.citations import check_citations
from codesearch.answering.context import Source
from codesearch.answering.llm import ChatModel
from codesearch.answering.prompt import NOT_FOUND, NOT_SHOWN, USE_SYSTEM_PROMPT, build_use_prompt
from codesearch.answering.service import Answer
from codesearch.db.models import Chunk, File, Symbol
from codesearch.graph.impact import DEFAULT_DEPTH, Dependent, GraphSymbol, Impact
from codesearch.graph.model import EdgeKind
from codesearch.graph.store import find_symbols, load_graph
from codesearch.search.query import analyse
from codesearch.telemetry import stage

# How many dependents are named in one sentence of the summary.
MAX_NAMED = 6
# How many of them the model is asked about, one question each.
MAX_DESCRIBED = 4
# How much of a long function the model is shown around the line in question.
_LINES_AROUND = 25
_MAX_SENTENCE = 320

_VERBS = {
    EdgeKind.IMPORT: "imports",
    EdgeKind.CALL: "calls",
    EdgeKind.INHERIT: "inherits from",
    EdgeKind.DECORATE: "is decorated with",
    EdgeKind.USE: "uses",
}

# Words of a sentence about what might happen rather than about what the code does.
_SPECULATION = re.compile(
    r"\b(might|may|could|would|should|possibly|probably|likely|potential(ly)?)\b", re.IGNORECASE
)
_CITATION = re.compile(r"\s*\[\d+(?:\s*,\s*\d+)*\]")
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# What reads as a name taken from code: anything in backticks, a dotted or
# underscored name, a word with a capital inside it.
_CODE_LIKE = re.compile(
    r"`([^`]+)`"
    r"|\b[A-Za-z_][A-Za-z0-9_]*(?:[._][A-Za-z0-9_]+)+\b"
    r"|\b[A-Za-z][a-z0-9]+[A-Z][A-Za-z0-9]*\b"
)

# Questions about who depends on something, rather than about what something does.
_ABOUT_DEPENDENTS = re.compile(
    r"\b(break|breaks|broken|affect|affects|affected|impact|impacts|depends? on|dependents?"
    r"|callers?|who (calls|uses)|what (calls|uses)|which .* (calls?|uses?)|used by|called by"
    r"|usages? of|uses of|where is .* (used|called))\b",
    re.IGNORECASE,
)


def impact_subjects(question: str) -> list[str]:
    """Names the question may be asking the dependents of; empty if it asks something else.

    The names still have to be looked up: a capitalised word is only a candidate.
    """
    if not _ABOUT_DEPENDENTS.search(question):
        return []
    analysis = analyse(question)
    return [*analysis.identifiers, *analysis.maybe_identifiers]


def _production_first(dependents: Sequence[Dependent]) -> list[Dependent]:
    """What breaks for users before what only a test would notice; nearest first in each."""
    return sorted(dependents, key=lambda d: (d.symbol.is_test, d.distance))


def summarise(impact: Impact, numbers: dict[int, int]) -> str:
    """The dependents in a few sentences, taken straight from the graph.

    What is said when there is no usable description from the model: less
    fluent, but every word of it is a fact the analysis established.
    """
    target = impact.target.qualified_name
    if not impact.dependents:
        return f"Static analysis found nothing in the repository that depends on `{target}`."

    def named(dependents: Sequence[Dependent]) -> str:
        parts = []
        for dependent in dependents[:MAX_NAMED]:
            number = numbers.get(dependent.symbol.id)
            parts.append(
                f"`{dependent.symbol.qualified_name}`" + (f" [{number}]" if number else "")
            )
        more = len(dependents) - MAX_NAMED
        return ", ".join(parts) + (f" and {more} more" if more > 0 else "")

    production = [d for d in impact.dependents if not d.symbol.is_test]
    tests = [d for d in impact.dependents if d.symbol.is_test]
    direct = [d for d in production if d.distance == 1]
    further = [d for d in production if d.distance > 1]

    sentences = []
    if direct:
        sentences.append(f"`{target}` is used directly by {named(direct)}.")
    else:
        sentences.append(f"Nothing outside the tests uses `{target}` directly.")
    if further:
        sentences.append(f"Through those, a change also reaches {named(further)}.")
    if tests:
        sentences.append(
            f"In the tests, {len(tests)} places depend on it, among them {named(tests[:3])}."
        )
    if any(d.confidence == "override" for d in impact.dependents):
        sentences.append(
            "Some reach it only when the object they call is of a subclass, which is "
            "decided at run time."
        )
    if any(d.confidence == "name" for d in impact.dependents):
        sentences.append(
            "Some of these were matched by method name alone and may not really use it."
        )
    return " ".join(sentences)


def impact_sources(
    session: Session, repo_id: int, impact: Impact, max_sources: int, max_chars: int
) -> tuple[list[Source], dict[int, int]]:
    """The code of the target and of its nearest dependents, as numbered sources.

    Returns the sources and, for each symbol that got one, its source number.
    Production code comes before tests: that is what breaks for users.
    """
    wanted: list[GraphSymbol] = [impact.target]
    wanted += [dependent.symbol for dependent in _production_first(impact.dependents)]

    statement = (
        select(File.path, Chunk.title, Chunk.kind, Chunk.start_line, Chunk.end_line, Chunk.content)
        .join(File, File.id == Chunk.file_id)
        .where(Chunk.repo_id == repo_id, Chunk.title.in_({s.qualified_name for s in wanted}))
        .order_by(Chunk.start_line.desc())
    )
    # Descending, so that for a symbol split in parts the first part is kept.
    chunks: dict[tuple[str, str], tuple[str, int, int, str]] = {
        (path, title): (kind, start_line, end_line, content)
        for path, title, kind, start_line, end_line, content in session.execute(statement)
    }

    sources: list[Source] = []
    numbers: dict[int, int] = {}
    used = 0
    for symbol in wanted:
        if len(sources) == max_sources:
            break
        chunk = chunks.get((symbol.path, symbol.qualified_name))
        if chunk is None or symbol.id in numbers:
            continue  # e.g. a nested function: it has no chunk of its own
        kind, start_line, end_line, content = chunk
        if sources and used + len(content) > max_chars:
            continue
        used += len(content)
        numbers[symbol.id] = len(sources) + 1
        sources.append(
            Source(
                number=len(sources) + 1,
                path=symbol.path,
                start_line=start_line,
                end_line=end_line,
                kind=kind,
                title=symbol.qualified_name,
                content=content,
            )
        )
    return sources, numbers


def _short(symbol: GraphSymbol) -> str:
    """The name the code itself uses: `charge`, or the class for its constructor."""
    parts = symbol.qualified_name.split(".")
    return parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]


def _around(source: Source, line: int) -> tuple[str, str | None]:
    """The code to show for a dependency written on `line`, and the text of that line.

    A long function is cut down to its first line and the lines around the one in
    question. Where the lines of the source cannot be counted, all of it is shown
    and the line is left unquoted.
    """
    lines = source.content.split("\n")
    counted = len(lines) == source.end_line - source.start_line + 1
    if not counted or not source.start_line <= line <= source.end_line:
        return source.content, None
    at = line - source.start_line
    written = lines[at].strip() or None
    first, last = max(at - _LINES_AROUND, 0), min(at + _LINES_AROUND + 1, len(lines))
    shown = lines[first:last]
    if first > 0:
        shown = [lines[0], "    ...", *shown]
    if last < len(lines):
        shown.append("    ...")
    return "\n".join(shown), written


def usable_sentence(reply: str, target: str, known_text: str) -> str | None:
    """The model's one sentence if it can be shown, otherwise None.

    It has to be about the thing asked about (name it), state what the code does
    rather than what might happen, and use no name that the code it was shown
    does not contain: that is how an invented function gives itself away.
    """
    if NOT_SHOWN.rstrip(".").lower() in reply.lower() or NOT_FOUND.rstrip(".").lower() in (
        reply.lower()
    ):
        return None
    lines = [line.strip(" -*\t") for line in reply.strip().splitlines() if line.strip(" -*\t")]
    if not lines:
        return None
    # The first sentence only: whatever follows was not asked for.
    sentence = re.split(r"(?<=[.!?])\s+(?=[A-Z`])", _CITATION.sub("", lines[0]))[0].strip()
    if not sentence or len(sentence) > _MAX_SENTENCE:
        return None
    if target.lower() not in sentence.lower() or _SPECULATION.search(sentence):
        return None
    known = {word.lower() for word in _WORD.findall(known_text)}
    for match in _CODE_LIKE.finditer(sentence):
        if any(word.lower() not in known for word in _WORD.findall(match.group())):
            return None
    return sentence


def explain_impact(
    session: Session,
    repo_id: int,
    impact: Impact,
    chat: ChatModel,
    *,
    max_sources: int,
    max_context_chars: int,
) -> Answer:
    """Say in words what depends on the target, citing the code of the dependents.

    The first paragraph is the summary taken from the graph: every word of it is
    something the analysis established. Then, for the nearest direct dependents,
    the model is shown the code of one at a time and asked for one sentence on how
    it uses the target. A sentence is added, under the number of the code it was
    written from, only if it passes the checks in `usable_sentence`; the citation
    is attached here and not by the model, so it cannot point at the wrong source.
    """
    sources, numbers = impact_sources(session, repo_id, impact, max_sources, max_context_chars)
    target = impact.target.qualified_name
    question = f"What depends on `{target}`?"
    summary = summarise(impact, numbers)
    # Where each dependency is written was found by the analysis, not by the model.
    call_sites = {(dependent.path, dependent.line) for dependent in impact.dependents}

    def answer(text: str, *, by_model: bool) -> Answer:
        cited = check_citations(text, sources, call_sites).cited
        return Answer(question, text, cited, sources, [], False, by_model=by_model)

    asked = [
        dependent
        for dependent in _production_first(impact.dependents)
        # An import says only that the name is brought in: the use is elsewhere.
        if dependent.distance == 1
        and dependent.kind != EdgeKind.IMPORT
        and dependent.symbol.id in numbers
    ][:MAX_DESCRIBED]
    if not asked:
        # Nothing to put into words, or no code to show the model: the facts as they are.
        return answer(summary, by_model=False)

    by_number = {source.number: source for source in sources}
    # How the thing is defined, `def charge(self, order)`: what it can be passed.
    signature = session.scalar(select(Symbol.signature).where(Symbol.id == impact.target.id))
    described: list[str] = []
    with stage("llm", questions=len(asked)):
        for dependent in asked:
            number = numbers[dependent.symbol.id]
            code, written = _around(by_number[number], dependent.line)
            reply = chat.complete(
                USE_SYSTEM_PROMPT,
                build_use_prompt(
                    dependent.symbol.qualified_name,
                    target,
                    _VERBS[dependent.kind],
                    code,
                    line=dependent.line,
                    written=written,
                    signature=signature,
                ),
            )
            known_text = f"{code} {target} {dependent.symbol.qualified_name} {signature or ''}"
            sentence = usable_sentence(reply, _short(impact.target), known_text)
            if sentence is not None:
                described.append(f"- {sentence.rstrip('.')} [{number}].")
    if not described:
        return answer(summary, by_model=False)
    return answer(summary + "\n\n" + "\n".join(described), by_model=True)


def answer_about_dependents(
    session: Session,
    repo_id: int,
    question: str,
    chat: ChatModel,
    *,
    max_sources: int,
    max_context_chars: int,
    depth: int = DEFAULT_DEPTH,
) -> Answer | None:
    """Answer "what uses X" or "what breaks if I change X" from the graph.

    None when the question is not of that kind, or names nothing the repository
    defines; the caller then answers it by search as usual.
    """
    for name in impact_subjects(question):
        symbols = find_symbols(session, repo_id, name, limit=1)
        if symbols:
            with stage("graph"):
                impact = load_graph(session, repo_id).impact(symbols[0].id, depth)
            answer = explain_impact(
                session,
                repo_id,
                impact,
                chat,
                max_sources=max_sources,
                max_context_chars=max_context_chars,
            )
            return replace(answer, question=question)
    return None
