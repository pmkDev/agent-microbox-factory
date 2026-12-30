"""The `factory` command."""

import argparse
import math
import os
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from factory.amp import Amp
from factory.controller import Controller, stop_runs
from factory.directory import Factory, load_factory
from factory.github import GitHub, KeyFileError
from factory.interface import Interface
from factory.interrupt import interrupted_by_signals
from factory.labels import create_missing_labels
from factory.limits import Allowed, Limits
from factory.monitoring import Links, Monitoring
from factory.plan import Plan, load_plan
from factory.problem import Problem, RefusedError
from factory.record import Records, export
from factory.rules import FACTORY_FILE
from factory.service import ServiceError
from factory.state import State, StateError, StopMark
from factory.take_skills import TakeError, take_skills
from factory.trial import Case, Trial, TrialError, Verdict, read_set
from factory.trial_bug import BugTrial
from factory.trial_result import TrialResult, last_of_each, place_for_result
from factory.trial_review import ReviewTrial
from factory.version import controller_version
from factory.version_file import ALLOWED_FILE, approved_plan, write_version_file

# In the state directory.
_RECORDS = "records"
_FREE_MODE = (
    "WARNING: free mode. Nobody checked whether the version of a factory was approved or tried. "
    "Its skills can hold hidden instructions, so read the results with more care (docs/versions.md)"
)
_NO_MODE = (
    "no version was checked, because neither --safe-mode nor --free-mode was given "
    "(docs/versions.md)"
)
# Where docs/page.md makes them reachable.
_DETAILS = {"grafana": "http://localhost:3001", "langfuse": "http://localhost:3000"}


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="factory")
    parser.add_argument("--version", action="version", version=f"%(prog)s {controller_version()}")
    commands = parser.add_subparsers(dest="command", required=True)
    formatter = argparse.ArgumentDefaultsHelpFormatter
    check = commands.add_parser(
        "check",
        help="say whether a factory directory can be used, without starting anything",
        description="Exits with 0 when the directory is accepted and with 1 when it is refused.",
    )
    check.add_argument("directory", type=Path)
    check.set_defaults(do=_check)

    take = commands.add_parser(
        "take-skills",
        help="copy skills that APM has fetched into a factory, and keep where they came from",
        description="Reaches no network. Changes nothing when one of them cannot be used "
        "(docs/skills.md).",
        formatter_class=formatter,
    )
    take.add_argument("directory", type=Path, help="the factory directory")
    take.add_argument("fetched", type=Path, help="the folder where `apm install` was called")
    take.add_argument(
        "--skill", action="append", required=True, help="its name; may be given several times"
    )
    take.add_argument("--worker", help="only for this one; without it, for all workers")
    take.set_defaults(do=_take)

    version = commands.add_parser(
        "version",
        help="write the version file of a factory, which a person commits to approve the version",
        description="Writes <directory>.version.json next to the directory, or says why there can "
        "be no version of it (docs/versions.md).",
        formatter_class=formatter,
    )
    version.add_argument("directory", type=Path, help="the factory directory")
    version.add_argument(
        "--trial",
        type=Path,
        action="append",
        default=[],
        help="the result of a passed trial of this factory; may be given several times",
    )
    version.add_argument(
        "--allowed-sources",
        type=Path,
        help=f"the list of allowed sources of skills; without it, {ALLOWED_FILE} next to the "
        "directory",
    )
    version.set_defaults(do=_version)

    run = commands.add_parser(
        "run",
        help="carry out factories: find work on GitHub and have it done by AMP",
        description="Runs until it is ended (docs/controller.md).",
        formatter_class=formatter,
    )
    _describe_run(run)
    run.set_defaults(do=_run)

    stop = commands.add_parser(
        "stop",
        help="stop all work: end the runs of the factories and start nothing until `resume`",
        formatter_class=formatter,
    )
    _with_state(stop)
    _with_amp(stop)
    stop.set_defaults(do=_stop)

    resume = commands.add_parser(
        "resume", help="let work start again after `stop`", formatter_class=formatter
    )
    _with_state(resume)
    resume.set_defaults(do=_resume)

    records = commands.add_parser(
        "export",
        help="copy the evidence records, one JSON file for each work item",
        description="It can be used while the controller works (docs/evidence-record.md).",
        formatter_class=formatter,
    )
    records.add_argument("target", type=Path, help="the directory to copy them to")
    _with_state(records)
    records.set_defaults(do=_export)

    labels = commands.add_parser(
        "labels",
        help="create the labels that factories use in their target repositories, if missing",
        formatter_class=formatter,
    )
    _with_factories(labels)
    _with_github(labels)
    labels.set_defaults(do=_labels)

    trial = commands.add_parser(
        "trial",
        help="have a factory find or fix planted bugs, and say if it passed",
        description="Has a review factory review pull requests, or a bugfix factory fix bugs, one "
        "case after the other. With a real model that costs money. Exits with 0 when every case "
        "of the set passed, and with 1 otherwise (trials/README.md).",
        formatter_class=formatter,
    )
    trial.add_argument("directory", type=Path, help="the factory directory")
    trial.add_argument("cases", type=Path, help="the trial set, such as trials/review")
    trial.add_argument(
        "--case",
        action="append",
        default=[],
        help="only this one, so that the trial cannot pass; may be given several times",
    )
    trial.add_argument(
        "--repeat-failed",
        action="store_true",
        help="try a failed case once more, which costs as much again; the result says so",
    )
    trial.add_argument(
        "--without-skills",
        action="store_true",
        help="leave out the factory's skills, to compare; never counts for a version",
    )
    trial.add_argument(
        "--result",
        type=Path,
        help="the file to write the result to; without it, trial-<time>.json where you are",
    )
    _with_amp(trial)
    trial.add_argument(
        "--poll-seconds", type=_seconds, default=5.0, help="the time between two looks at a run"
    )
    _with_mock_model(trial)
    trial.set_defaults(do=_trial)

    options = parser.parse_args(arguments)
    try:
        return options.do(options)
    except _RefusedDirectoryError as refused:
        _print_refused(refused)
    except _RefusedDirectoriesError as error:
        for refused in error.refused:
            _print_refused(refused)
    except (StateError, KeyFileError, ServiceError, TakeError, TrialError) as error:
        _say(str(error))
    return 1


def _check(options: argparse.Namespace) -> int:
    directory: Path = options.directory
    (factory,) = _each([directory], load_factory)
    print(_one_line(f"{directory}: accepted"))
    for line in _summary(factory):
        print(f"  {_one_line(line)}")
    return 0


def _take(options: argparse.Namespace) -> int:
    (taken,) = _each(
        [options.directory],
        lambda root: take_skills(root, options.fetched, options.skill, options.worker),
    )
    for skill, before in taken.skills:
        if before is None:
            what = "new"
        elif before == skill.source:
            what = "as before"
        else:
            other = "" if before.source == skill.source.source else f"{before.source} at "
            what = f"instead of {other}{before.commit}"
        print(_one_line(f"{skill} ({what})"))
    for left in taken.left_out:
        print(_one_line(f"not taken from {left.package}:"))
        for what, names in (("skills", left.skills), ("the rest", left.rest)):
            print(f"  {what}: {_one_line(', '.join(names) or 'none')}")
    return 0


def _version(options: argparse.Namespace) -> int:
    (written,) = _each(
        [options.directory],
        lambda root: write_version_file(root, options.trial, options.allowed_sources),
    )
    print(_one_line(f"{written.file}: written"))
    for line in written.lines():
        print(f"  {_one_line(line)}")
    return 0


def _with_factories(command: argparse.ArgumentParser) -> None:
    command.add_argument("directory", type=Path, nargs="+", help="a factory directory")


def _with_github(command: argparse.ArgumentParser) -> None:
    command.add_argument("--app-id", required=True, help="the id of the GitHub App")
    command.add_argument("--key-file", required=True, type=Path, help="the App's private key")
    command.add_argument(
        "--github-api-url", type=_url, default="https://api.github.com", help="GitHub's API"
    )


def _with_amp(command: argparse.ArgumentParser) -> None:
    command.add_argument("--amp-url", type=_url, default="http://127.0.0.1:8080", help="AMP")


def _with_state(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--state-dir",
        type=Path,
        default=Path("/var/lib/factory"),
        help="where the controller keeps what it has to know after a restart",
    )


def _describe_run(run: argparse.ArgumentParser) -> None:
    _with_factories(run)
    _with_github(run)
    _with_amp(run)
    _with_state(run)
    modes = run.add_mutually_exclusive_group()
    modes.add_argument(
        "--safe-mode",
        dest="mode",
        action="store_const",
        const="safe",
        help="start only factories that match their version files (docs/versions.md)",
    )
    modes.add_argument(
        "--free-mode",
        dest="mode",
        action="store_const",
        const="free",
        help="check no version, and say so in every pull request, every review and on the page",
    )
    run.add_argument("--github-url", type=_url, default="https://github.com", help="git on GitHub")
    run.add_argument(
        "--interface",
        type=Path,
        help="the socket to make for the page, which reads there (docs/page.md); none without it",
    )
    run.add_argument(
        "--prometheus-url",
        type=_url,
        help="AMP's Prometheus, for the state of AMP on the page; not shown without it",
    )
    for name, address in _DETAILS.items():
        what = f"AMP's {name.capitalize()}, for the page's link to it"
        what += f"; {address} with --prometheus-url"
        run.add_argument(f"--{name}-url", type=_url, help=what)
    run.add_argument(
        "--poll-seconds", type=_seconds, default=60.0, help="the time between two looks"
    )
    limits = Limits()
    for option, default, what in (
        ("--max-work-items-at-once", limits.at_once, "for each factory; its own can be lower"),
        ("--max-work-items-per-day", limits.per_day, "in UTC, for each factory, as above"),
        ("--max-runs-per-work-item", limits.runs, "retries included, as above"),
        ("--max-amp-runs", Allowed.amp_runs, "runs in AMP at once, over all factories"),
    ):
        run.add_argument(option, type=_count, default=default, help=what)
    run.add_argument(
        "--max-dollars-per-work-item",
        type=_dollars,
        help="no other run starts for one that has cost this much, as above; no limit without it",
    )
    run.add_argument(
        "--max-review-hours",
        type=_hours,
        default=Allowed.review_hours,
        help="how long a draft of the factory may wait for its review, before a person takes over",
    )
    _with_mock_model(run)


def _with_mock_model(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--allow-mock-model", action="store_true", help="work also while AMP has the mock model"
    )


def _url(text: str) -> str:
    """Tokens and tasks travel to it, so it is encrypted or on this machine."""
    url = urlsplit(text)
    local = url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost", "::1")
    if not (url.hostname and (url.scheme == "https" or local)):
        raise argparse.ArgumentTypeError("must be https://…, or http:// on this machine")
    return text.rstrip("/")


def _seconds(text: str) -> float:
    seconds = float(text)
    if not 0 < seconds <= 3600:
        raise argparse.ArgumentTypeError("must be more than 0 and at most 3600")
    return seconds


def _count(text: str) -> int:
    count = int(text)
    if count < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return count


def _hours(text: str) -> float:
    hours = float(text)
    if not 0 < hours <= 24 * 365:
        raise argparse.ArgumentTypeError("must be more than 0 and at most a year")
    return hours


def _dollars(text: str) -> float:
    dollars = float(text)
    if not 0 < dollars < math.inf:
        raise argparse.ArgumentTypeError("must be more than 0")
    return dollars


class _RefusedDirectoryError(Exception):
    """A directory is refused, with every reason against it."""

    def __init__(self, directory: Path, problems: list[Problem]) -> None:
        super().__init__(str(directory))
        self.directory = directory
        self.problems = problems


class _RefusedDirectoriesError(Exception):
    def __init__(self, refused: list[_RefusedDirectoryError]) -> None:
        super().__init__(", ".join(map(str, refused)))
        self.refused = refused


def _print_refused(refused: _RefusedDirectoryError) -> None:
    print(_one_line(f"{refused.directory}: refused"), file=sys.stderr)
    for problem in refused.problems:
        print(f"  {_one_line(str(problem))}", file=sys.stderr)


def _run(options: argparse.Namespace) -> int:
    if options.mode == "safe":
        approved = _all(options.directory, approved_plan)
        plans = [one.plan for one in approved]
        checked = [
            f"{one.plan.name}: safe mode, approved by {one.file}; {one.not_tried}"
            for one in approved
        ]
    else:
        plans = _each(options.directory, load_plan)
        checked = [_FREE_MODE if options.mode == "free" else _NO_MODE]
    names = [plan.name for plan in plans]
    for directory, name in zip(options.directory, names, strict=True):
        if names.count(name) > 1:
            problem = Problem(FACTORY_FILE, "name", "another factory has the same name")
            raise _RefusedDirectoryError(directory, [problem])
    github = _github(options)
    state = State(options.state_dir, to_write=True)
    allowed = Allowed(
        limits=Limits(
            at_once=options.max_work_items_at_once,
            per_day=options.max_work_items_per_day,
            runs=options.max_runs_per_work_item,
            dollars=options.max_dollars_per_work_item,
        ),
        amp_runs=options.max_amp_runs,
        mock_model=options.allow_mock_model,
        review_hours=options.max_review_hours,
        mode=options.mode,
    )
    for line in checked:
        _say(line)
    for plan in plans:
        where = ", ".join(plan.repositories)
        _say(f"{plan.name}: looking for work in {where} every {options.poll_seconds:g} s")
    amp = Amp(options.amp_url)
    records = Records(options.state_dir / _RECORDS)
    controller = Controller(plans, allowed, state, records, github, options.github_url, amp, _say)
    if options.interface is not None:
        # Without its Prometheus nothing says that AMP has any monitoring to link to.
        usual = _DETAILS if options.prometheus_url else {}
        links = Links(
            grafana=options.grafana_url or usual.get("grafana"),
            langfuse=options.langfuse_url or usual.get("langfuse"),
        )
        monitoring = Monitoring(options.prometheus_url, links)
        interface = Interface(
            plans, allowed, options.state_dir, _RECORDS, options.github_url, amp, monitoring, _say
        )
        interface.serve(options.interface)
        _say(f"the page can read at {options.interface}")
    try:
        with interrupted_by_signals():
            controller.work(options.poll_seconds)
    except KeyboardInterrupt:
        _say("stopped")
    return 0


def _stop(options: argparse.Namespace) -> int:
    # First, so that it holds whatever happens to the rest. The controller sees it too, and stops
    # a run that starts in this moment.
    StopMark(options.state_dir).set()
    _say("nothing starts any more, until `factory resume`")
    everything = stop_runs(State(options.state_dir, to_write=False), Amp(options.amp_url), _say)
    return 0 if everything else 1


def _resume(options: argparse.Namespace) -> int:
    StopMark(options.state_dir).clear()
    _say("work can start again")
    return 0


def _export(options: argparse.Namespace) -> int:
    count = export(options.state_dir / _RECORDS, options.target)
    _say(f"{count} records are in {options.target}")
    return 0


def _labels(options: argparse.Namespace) -> int:
    github = _github(options)
    _each(options.directory, lambda directory: create_missing_labels(directory, github, _say))
    return 0


def _trial(options: argparse.Namespace) -> int:
    without_skills: bool = options.without_skills
    (plan,) = _each(
        [options.directory], lambda folder: load_plan(folder, without_skills=without_skills)
    )
    if plan.first.proof == "reproduced":
        return _try_all(BugTrial, plan, options)
    return _try_all(ReviewTrial, plan, options)


def _try_all[C: Case](kind: type[Trial[C]], plan: Plan, options: argparse.Namespace) -> int:
    amp = Amp(options.amp_url)
    trial = kind(plan, amp, mock_model=options.allow_mock_model, poll_seconds=options.poll_seconds)
    (trial_set,) = _each(
        [options.cases], lambda folder: read_set(folder, trial.read_case, options.case)
    )
    file = place_for_result(options.result)
    trial.check_model()
    verdicts: list[Verdict] = []
    try:
        with interrupted_by_signals():
            for case in trial_set.cases:
                for verdict in trial.tries(case, _say, repeat=options.repeat_failed):
                    verdicts.append(verdict)
                    for line in verdict.lines():
                        _print(line)
    except KeyboardInterrupt:
        _say("stopped")
    finally:  # also when nobody reads the output any more: the runs are paid for
        result = TrialResult(
            plan,
            trial_set,
            last_of_each(verdicts),
            without_skills=options.without_skills,
            model=trial.model,
            cost=trial.cost,
        )
        result.write(file)
        _say(f"the result is in {file}")
    for line in ("", *result.lines()):
        _print(line)
    return 0 if result.has_passed else 1


def _all[T](directories: list[Path], use: Callable[[Path], T]) -> list[T]:
    """As `_each`, but looks at every directory before it refuses."""
    done: list[T] = []
    refused: list[_RefusedDirectoryError] = []
    for directory in directories:
        try:
            done += _each([directory], use)
        except _RefusedDirectoryError as error:
            refused.append(error)
    if refused:
        raise _RefusedDirectoriesError(refused)
    return done


def _each[T](directories: list[Path], use: Callable[[Path], T]) -> list[T]:
    done: list[T] = []
    for directory in directories:
        try:
            done.append(use(directory))
        except RefusedError as refused:
            raise _RefusedDirectoryError(directory, refused.problems) from refused
    return done


def _github(options: argparse.Namespace) -> GitHub:
    try:
        return GitHub(options.github_api_url, options.app_id, options.key_file.read_text())
    except (OSError, UnicodeDecodeError) as error:
        reason = getattr(error, "strerror", None) or "not a text file"
        raise KeyFileError(f"{options.key_file}: cannot be read: {reason}") from None
    except KeyFileError as error:
        raise KeyFileError(f"{options.key_file}: {error}") from None


def _print(line: str) -> None:
    """For a trial, whose exit code has a meaning also when nobody reads the output any more."""
    try:
        print(_one_line(line), flush=True)
    except OSError as error:
        # Python would try to write the rest once more at the end, and exit with 120 for that.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        raise TrialError(f"the output cannot be written: {error.strerror}") from error


def _say(text: str) -> None:
    print(_one_line(text), file=sys.stderr, flush=True)


def _summary(factory: Factory) -> list[str]:
    stages = ", ".join(f"{stage.name} (proof: {stage.proof})" for stage in factory.stages)
    return [
        f"name: {factory.name}",
        f"fingerprint: {factory.fingerprint}",
        f"repositories: {', '.join(factory.repositories)}",
        f"foreman: {factory.foreman}",
        f"workers: {', '.join(factory.workers)}",
        f"stages: {stages}",
        f"automations: {', '.join(factory.automations) or 'none'}",
        *(f"foreign skill: {skill}" for skill in factory.foreign_skills),
    ]


def _one_line(text: str) -> str:
    """Text from a directory cannot start a line, steer a terminal or command a GitHub runner.

    A runner takes `::` at the start of a line, and `##[` anywhere in it, as a command.
    """
    line = "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in text)
    if line.lstrip().startswith("::"):
        line = line.replace("::", r"\x3a\x3a", 1)
    return line.replace("##[", r"#\x23[")


def entrypoint() -> None:
    sys.exit(main())


if __name__ == "__main__":
    entrypoint()
