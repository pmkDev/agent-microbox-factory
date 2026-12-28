"""The findings of a reviewer: from the patch of its run to the text of a review.

They are one file in the patch (`factory/answer.py`), shown as text. The rest is discarded.
"""

import re
from dataclasses import dataclass

from factory.answer import read_answer, schema_text

FINDINGS_FILE = ".factory/findings.json"
_SCHEMA = "findings.schema.json"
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

# One finding, as `shown` writes it.
_SHOWN = re.compile(
    r"\*\*\d+\. (?P<weight>Must fix|Optional)\*\*\n\n"
    r"(?P<fence>`{3,})text\n(?P<text>.*?)\n(?P=fence)(?:\n+|\Z)",
    re.DOTALL,
)


@dataclass(frozen=True)
class Finding:
    file: str
    line: int
    problem: str
    consequence: str
    must_fix: bool


def findings_schema() -> str:
    return schema_text(_SCHEMA)


def read_findings(patch: str) -> list[Finding]:
    """Raises `NoAnswerError`."""
    document = read_answer(patch, FINDINGS_FILE, _SCHEMA)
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


def must_fix_in(text: str) -> list[str] | None:
    """The findings that must be fixed in a text that `shown` begins, or None when it does not begin
    with findings. The fence of each is longer than any in it, so none can end itself."""
    if text.startswith("No findings."):
        return []
    found, must_fix = 0, list[str]()
    while finding := _SHOWN.match(text):
        found += 1
        if finding["weight"] == "Must fix":
            must_fix.append(finding["text"])
        text = text[finding.end() :]
    return must_fix if found else None


def file_of(finding: str) -> str:
    """The file that a finding is about, from what `must_fix_in` gives of it."""
    return finding.partition("\n")[0].rpartition(":")[0].removeprefix("./")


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


def credentials_in(text: str) -> set[str]:
    return {match[0] for match in _CREDENTIAL.finditer(text)}


def without_credentials(text: str) -> str:
    return _CREDENTIAL.sub("[credential removed]", text)
