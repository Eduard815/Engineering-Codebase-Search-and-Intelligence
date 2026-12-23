"""The instructions and the question as the language model sees them."""

from collections.abc import Sequence

from codesearch.answering.context import Source

# Returned verbatim by the model when the sources do not contain the answer,
# so that an abstention can be recognised without guessing.
NOT_FOUND = "I could not find this in the indexed sources."

SYSTEM_PROMPT = f"""\
You answer questions about a software repository, using only the numbered sources given to you.

Rules:
- Use only what the sources say. Do not rely on what you know about this or any other project.
- End every sentence with the number of the source it comes from, in square brackets: [1]. \
Use [2][3] when a sentence draws on two sources. Cite only numbers that appear in the sources.
- Name the functions, classes and files involved, so the reader knows where to look.
- Be brief: a few sentences, or a short list. Quote code only when the question needs it.
- If the question is just a name, say what that thing is and does.
- If the sources do not contain the answer, reply with exactly: {NOT_FOUND}

The form of an answer, with the statements themselves left out:
<what the code does, naming the function or class> [2]. <a second statement> [2][4].\
"""
# The form above names no function and states no fact on purpose. It used to be a
# worked example about a token being validated, and a small model gave that
# example back as its answer to a question about Django's CSRF token, with
# citations that passed the check because the numbers existed.

# Returned verbatim by the model when the code it is shown does not say how the
# thing is used.
NOT_SHOWN = "The code does not show this."

# For describing how one piece of code uses another. The dependents themselves come
# from static analysis; the model is shown one of them at a time, with the line the
# dependency is written on, and asked for a single sentence about it. Asked instead
# to describe all of them at once from a list and several sources, a small model
# copied the list back, looped, or wrote about what "might" break.
USE_SYSTEM_PROMPT = f"""\
You are shown one piece of code from a software repository and the line of it that uses \
something defined elsewhere. Say in one sentence how the code uses that thing: what it \
passes to it, or what it does with the result.

Rules:
- One sentence of at most 30 words, beginning with the name of the code shown.
- Say only what the code shows. Do not say what could go wrong, and give no advice.
- Write names exactly as the code writes them.
- If the code does not show how the thing is used, reply with exactly: {NOT_SHOWN}\
"""

# Repeated after the sources, where a small model is most likely to follow it:
# by then the system prompt is thousands of tokens behind. The way out ("I could
# not find this") is deliberately not repeated here: said last, a small model
# takes it even when the answer is in front of it.
_REMINDER = (
    "Answer from the sources above only. End every sentence with the number of the "
    "source it comes from, like [1]."
)

# Sent when an answer came back without a single citation.
_CITE_AGAIN = (
    "Your previous answer cited no source:\n\n{answer}\n\n"
    "Write it again so that every sentence ends with the number of the source it comes "
    "from, like [1]. Keep only statements that a source supports."
)


def format_sources(sources: Sequence[Source]) -> str:
    # Tags rather than code fences: documentation sources contain fences of their own.
    return "\n\n".join(
        f'<source number="{source.number}" location="{source.location}" '
        f'kind="{source.kind}" name="{source.title}">\n{source.content}\n</source>'
        for source in sources
    )


def build_user_prompt(question: str, sources: Sequence[Source]) -> str:
    return f"{format_sources(sources)}\n\nQuestion: {question}\n\n{_REMINDER}"


def build_use_prompt(
    dependent: str,
    target: str,
    verb: str,
    code: str,
    *,
    line: int,
    written: str | None,
    signature: str | None,
) -> str:
    """Ask how `dependent`, whose `code` is given, uses `target` on that line.

    `written` is the text of the line and `signature` the first line of the
    target's definition, where they are known.
    """
    where = f"`{dependent}` {verb} `{target}` on line {line}"
    where += f":\n\n    {written}\n" if written else ".\n"
    defined = f"\n`{target}` is defined as `{signature}`.\n" if signature else ""
    return (
        f'<code name="{dependent}">\n{code}\n</code>\n\n{where}{defined}\n'
        f"In one sentence, how does `{dependent.rsplit('.', 1)[-1]}` use "
        f"`{target.rsplit('.', 1)[-1]}`?"
    )


def build_retry_prompt(question: str, sources: Sequence[Source], uncited_answer: str) -> str:
    """The same sources and question, plus the uncited answer and a request to cite."""
    return f"{format_sources(sources)}\n\nQuestion: {question}\n\n" + _CITE_AGAIN.format(
        answer=uncited_answer.strip()
    )
