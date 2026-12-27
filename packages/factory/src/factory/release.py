"""Whether a person with the right to do so has released a work item, and in which form.

The label is the release. It counts when an account with write access set it, and it covers what
could be seen then. So an issue must not have been edited since. A branch in the target repository
only changes by the hands of people with write access, so there the label also covers later commits.
Everybody else's pull request is released at one commit, with its title, its base and its
text, which names the issues that it closes.

One thing needs no label: a draft that this App itself opened, because a person has released the
issue behind it.
"""

from collections.abc import Callable, MutableMapping
from dataclasses import dataclass

from factory.github import Subject


@dataclass(frozen=True)
class Release:
    id: str
    by: str
    at: str


@dataclass(frozen=True)
class NoRelease:
    """The label is set, and yet nothing may start. Says why, for people on GitHub."""

    id: str
    reason: str


def release_of_draft(subject: Subject) -> Release | None:
    """The release of a draft of this App, or None when it is none, or none any more."""
    draft = subject.own_draft
    if draft is None or subject.state != "OPEN":
        return None
    return Release(f"draft {draft.id}", draft.by, draft.at)


def release_of(
    subject: Subject,
    labels: frozenset[str],
    may_write: Callable[[str], bool],
    released_commits: MutableMapping[str, str],
) -> Release | NoRelease | None:
    """The release by these labels, or None when one of them is not set.

    `released_commits` is where the commit of a stranger's pull request is written down when its
    release is seen for the first time.
    """
    if not labels <= subject.labels:
        return None
    last = {event.label: event for event in subject.labelled if event.label in labels}
    for label in sorted(labels):
        event = last.get(label)
        if event is None or event.by is None or not may_write(event.by):
            who = f"`{event.by}`, who" if event and event.by else "an account that"
            reason = f"The label `{label}` was set by {who} has no write access here."
            return NoRelease(event.id if event else f"no event for {label}", reason)
    # The order in which they were set: two can have the same time.
    release = [event for event in subject.labelled if event in last.values()][-1]
    assert release.by is not None  # noqa: S101 - checked above, for every label
    if subject.kind == "issue":
        # An edit in the same second may have come after it.
        if subject.edited_at is not None and subject.edited_at >= release.at:
            return NoRelease(release.id, "The issue was edited after its release.")
    elif subject.from_fork:
        if subject.edited_at is not None and subject.edited_at >= release.at:
            return NoRelease(
                release.id, "Its title, its text or its base was changed after its release."
            )
        # Nothing else on GitHub tells when a commit arrived: its own dates are its author's.
        if release.id not in released_commits and subject.updated_at <= release.at:
            released_commits[release.id] = subject.commit
        if released_commits.get(release.id) != subject.commit:
            reason = "Its commit is not, or not for certain, the one that was released."
            return NoRelease(release.id, reason)
    return Release(release.id, release.by, release.at)
