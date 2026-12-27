"""The findings of a reviewer: from the patch of its run to the text of a review.

Only a patch leaves a box, and all of it is an agent's word. One file in it is read, checked and
shown as text. The rest is discarded.
"""

import json
import re
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

from factory.schema import violations

FINDINGS_FILE = ".factory/findings.json"
_SCHEMA = "findings.schema.json"
_LARGEST_FILE = 256 * 1024
# A new text file, as `git diff` writes it. A link (mode 120000) or a file that was in the start
# commit already looks different, and so is no answer. In a patch, no line of a file's content
# stands at the beginning of a line.
_NEW_FILE = re.compile(
    rf"^diff --git a/{re.escape(FINDINGS_FILE)} b/{re.escape(FINDINGS_FILE)}\n"
    r"new file mode 100(?:644|755)\n"
    r"index .*\n"
    r"--- /dev/null\n"
    rf"\+\+\+ b/{re.escape(FINDINGS_FILE)}\n"
    r"@@ -0,0 \+1(?:,\d+)? @@\n"
    r"((?:\+.*\n?)+)",
    re.MULTILINE,
)
# What private keys, signed tokens and the credentials of GitHub, AWS, Google, Slack and of model
# providers look like. GitHub's tokens for an App are ghs_<app id>_<signed token>.
# Each reaches to the end of the credential, for the texts from which it is taken out.
_CREDENTIAL = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY(?s:.*?-----END [A-Z ]*PRIVATE KEY[A-Z ]*-----|.*)"
    # An underscore may be before it, as in TOKEN_ghp_….
    r"|(?<![A-Za-z0-9])(?:"
    r"eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]*"
    r"|gh[oprsu]_[\w.-]{16,}|github_pat_\w{16,}"
    r"|sk-(?:ant|proj)-[\w-]{8,}|xox[a-z]-[\w-]{8,}|AIza[\w-]{30,}"
    r"|(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])"
    r")"
)


class NoFindingsError(Exception):
    """The run left no findings that can be used. Says why, for people."""


@dataclass(frozen=True)
class Finding:
    file: str
    line: int
    problem: str
    consequence: str
    must_fix: bool


def schema_text() -> str:
    """The schema of the file, for the agent that has to write it."""
    return (files("factory") / "schemas" / _SCHEMA).read_text("utf-8")


def read_findings(patch: str) -> list[Finding]:
    match = _NEW_FILE.search(patch)
    if match is None:
        raise NoFindingsError(
            f"it did not create the file {FINDINGS_FILE}, or the repository's .gitignore hides it"
        )
    # Not splitlines(): it also splits where git does not.
    text = "\n".join(line[1:] for line in match[1].split("\n"))
    if len(text) > _LARGEST_FILE:
        raise NoFindingsError(f"{FINDINGS_FILE} is larger than {_LARGEST_FILE} characters")
    try:
        document: Any = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise NoFindingsError(f"{FINDINGS_FILE} is not JSON") from error
    for place, reason in violations(document, _SCHEMA):
        where = ".".join(map(str, place))
        raise NoFindingsError(f"{FINDINGS_FILE}: {f'{where}: ' if where else ''}{reason}")
    return [
        Finding(
            file=finding["file"],
            line=int(finding["line"]),
            problem=finding["problem"],
            consequence=finding["consequence"],
            must_fix=finding["mustFix"],
        )
        for finding in document["findings"]
    ]


def shown(findings: list[Finding]) -> str:
    """The findings in Markdown, those that must be fixed first."""
    if not findings:
        return "No findings."
    parts: list[str] = []
    for number, finding in enumerate(sorted(findings, key=lambda f: not f.must_fix), 1):
        weight = "Must fix" if finding.must_fix else "Optional"
        text = f"{finding.file}:{finding.line}\n{finding.problem}\n\n{finding.consequence}"
        parts.append(f"**{number}. {weight}**\n\n{as_text(text)}")
    return "\n\n".join(parts)


def as_text(untrusted: str) -> str:
    """Foreign text that stays text: no link, mention, image or markup comes out of it.

    A code block does that, with a fence that is longer than any in the text.
    """
    clean = "".join(c if c.isprintable() or c in "\n\t" else "\ufffd" for c in untrusted)
    longest = max((len(run) for run in re.findall("`+", clean)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{clean}\n{fence}"


def holds_credential(text: str) -> bool:
    return _CREDENTIAL.search(text) is not None


def without_credentials(text: str) -> str:
    return _CREDENTIAL.sub("[credential removed]", text)
