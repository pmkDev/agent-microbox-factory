"""The foreman's proposal: which steps are allowed now, and whether it names one of them.

The foreman is an agent that read the issue, so what it says is input. Whether a stage is proven is
not asked here and not of the foreman: that comes from `factory/proof.py`
(docs/adr/0002-foreman-proposes-controller-decides.md).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from factory.answer import NoAnswerError, read_answer, schema_text

STEP_FILE = ".factory/step.json"
# Where a blueprint ends.
END = "end"
_SCHEMA = "step.schema.json"


@dataclass(frozen=True)
class Way:
    """A stage that can be next, or `END`, and when to take it: text for the foreman."""

    stage: str
    when: str = ""


@dataclass(frozen=True)
class Step:
    # `stage`, `end`, `ask` or `give_up`.
    decision: str
    reason: str
    # Of the decision `stage`.
    stage: str = ""
    task: str = ""
    # Of the decision `ask`.
    question: str = ""


class RefusedStepError(Exception):
    """The run proposed none of the steps that are allowed now. Says why, for people and for the
    foreman. `step` is what was proposed, when that could be read. When it `is_final`, asking again
    would not help."""

    def __init__(self, reason: str, step: Step | None = None, *, is_final: bool = False) -> None:
        super().__init__(reason)
        self.step = step
        self.is_final = is_final


def allowed_ways(stage: str, proven: bool, ways: Sequence[Way]) -> tuple[Way, ...]:
    """Where the work can go on after a run at this stage, whose ways on in the blueprint are these.

    A stage is left only when its proof holds. Until then there is only another attempt at it.
    """
    if proven:
        return tuple(ways)
    return (
        Way(stage, "Another attempt at this stage. Its last one did not prove what it has to."),
    )


def read_step(patch: str, allowed: Sequence[Way]) -> Step:
    """The proposal in the patch of the foreman's run. Raises `RefusedStepError`."""
    try:
        document = read_answer(patch, STEP_FILE, _SCHEMA)
    except NoAnswerError as error:
        raise RefusedStepError(str(error)) from error
    step = Step(
        decision=document["decision"],
        reason=document["reason"],
        stage=document.get("stage", ""),
        task=document.get("task", ""),
        question=document.get("question", ""),
    )
    targets = [way.stage for way in allowed]
    stages = [name for name in targets if name != END]
    if step.decision == "stage" and step.stage not in stages:
        names = ", ".join(map(repr, stages)) or "none"
        raise RefusedStepError(
            f"the stage {step.stage!r} is not allowed now; these are: {names}", step
        )
    if step.decision == "end" and END not in targets:
        raise RefusedStepError("the work cannot end here as done", step)
    return step


def explained(allowed: Sequence[Way]) -> str:
    """What the foreman is told about the steps and the file for its answer."""
    lines = [
        f'- decision "{END}": the work is done. When: {way.when}'
        if way.stage == END
        else f'- decision "stage" with the stage "{way.stage}". When: {way.when}'
        for way in allowed
    ]
    lines += [
        '- decision "ask": people on the issue get a question, and nothing goes on until they '
        "have answered.",
        '- decision "give_up": a person takes over.',
    ]
    steps = "\n".join(lines)
    return (
        f"These steps are allowed now, and no other:\n\n{steps}\n\n"
        f"Write the one that you propose into the file {STEP_FILE}. Nothing else that you write "
        "or say is read. A program checks the file, refuses what is not in the list, and decides "
        "itself what is proven. The file is JSON and follows this schema:\n\n"
        f"{schema_text(_SCHEMA)}"
    )
