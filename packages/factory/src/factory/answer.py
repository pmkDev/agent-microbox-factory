"""The one file in which an agent answers: from the patch of its run to a checked document.

Only a patch leaves a box, and all of it is an agent's word. The file is read and checked against
its schema.
"""

import json
import re
from importlib.resources import files
from typing import Any

from factory.schema import violations

_LARGEST_FILE = 256 * 1024
_LONGEST_REASON = 1000
_HALF_CHARACTER = re.compile("[\ud800-\udfff]")


class NoAnswerError(Exception):
    """The run left no answer that can be used. Says why, for people."""


def schema_text(schema: str) -> str:
    """The schema of the file, for the agent that has to write it."""
    return (files("factory") / "schemas" / schema).read_text("utf-8")


def read_answer(patch: str, file: str, schema: str) -> Any:
    """The JSON document in this file, which the run has to have created."""
    match = _new_file(file).search(patch)
    if match is None:
        raise NoAnswerError(
            f"it did not create the file {file}, or the repository's .gitignore hides it"
        )
    # Not splitlines(): it also splits where git does not.
    text = "\n".join(line[1:] for line in match[1].split("\n"))
    if len(text) > _LARGEST_FILE:
        raise NoAnswerError(f"{file} is larger than {_LARGEST_FILE} characters")
    try:
        document: Any = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise NoAnswerError(f"{file} is not JSON") from error
    # JSON can name half a character ("\\ud800"), which can be neither sent nor stored later.
    if _HALF_CHARACTER.search(json.dumps(document, ensure_ascii=False)):
        raise NoAnswerError(f"{file} holds a character that does not exist")
    for place, reason in violations(document, schema):
        where = ".".join(map(str, place))
        text = f"{file}: {f'{where}: ' if where else ''}{reason}"
        # It may name a key, which the agent can make as long as the file.
        raise NoAnswerError(text if len(text) <= _LONGEST_REASON else f"{text[:_LONGEST_REASON]}…")
    return document


def _new_file(file: str) -> re.Pattern[str]:
    """A new text file, as `git diff` writes it.

    A link (mode 120000) or a file that was in the start commit already looks different, and so is
    no answer. In a patch, no line of a file's content stands at the beginning of a line.
    """
    name = re.escape(file)
    return re.compile(
        rf"^diff --git a/{name} b/{name}\n"
        r"new file mode 100(?:644|755)\n"
        r"index .*\n"
        r"--- /dev/null\n"
        rf"\+\+\+ b/{name}\n"
        r"@@ -0,0 \+1(?:,\d+)? @@\n"
        r"((?:\+.*\n?)+)",
        re.MULTILINE,
    )
