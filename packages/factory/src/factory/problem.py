"""Why a factory directory is refused."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Problem:
    """One reason: the file, the part of it (empty for the whole file) and what is wrong."""

    file: str
    part: str
    reason: str

    def __str__(self) -> str:
        return ": ".join(text for text in (self.file, self.part, self.reason) if text)


class RefusedError(Exception):
    """The directory is not a factory that can be used. Holds every reason that was found."""

    def __init__(self, problems: list[Problem]) -> None:
        super().__init__("\n".join(map(str, problems)))
        self.problems = problems
