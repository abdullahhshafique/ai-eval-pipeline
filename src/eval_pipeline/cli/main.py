"""The `evalctl` command-line interface (Phase 1).

This is the entry point Architecture.md §3 calls `evalctl (CLI)`. It
drives the Harness Core and owns every piece of user-facing I/O —
parsing args, printing the human summary, writing the JSON report, and
deciding the process exit code.

Two CLI-level rules from Rules.md §13 are enforced here, nowhere else:

- A local run NEVER fails because of scores. `evalctl run` exits 0 on
  any successful execution regardless of pass rate; it exits non-zero
  only for genuine execution errors (bad config, unresolvable Scorer,
  unknown case id, a run that could not be stored).
- Only CI mode (`--ci`) may regress-gate; a plain local run never fails on
  scores (Rules.md §13).

Subcommands (PRD §6, Phase 3):
    evalctl run --config PATH [--case ID] [--ci] [--save-baseline]
    evalctl history --config PATH
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from eval_pipeline.ci.regression_gate import check_regression, format_gate_summary
from eval_pipeline.core.aggregator import EmptyResultSetError
from eval_pipeline.core.config_loader import ConfigError, load_config
from eval_pipeline.core.harness import UnknownCaseError, run_project
from eval_pipeline.core.history import (
    HistoryError,
    get_baseline,
    get_pinned_baseline,
    list_runs,
    load_run,
    save_run,
    set_baseline,
)
from eval_pipeline.core.models import RunRecord
from eval_pipeline.core.registry import ScorerResolutionError
from eval_pipeline.core.report_writer import format_human_summary, write_json_report

# Distinct, documented exit codes so CI and shell scripts can tell a bad
# invocation (2, argparse's own), an execution failure (1), and a CI
# regression (3) apart from a clean run (0) — even though no score ever
# produces a non-zero code outside --ci mode.
_EXIT_OK = 0
_EXIT_EXECUTION_ERROR = 1
_EXIT_REGRESSION = 3


def _build_parser() -> argparse.ArgumentParser:
    """Construct the argument parser.

    Uses stdlib argparse rather than click because the harness's
    dependency list (pyproject.toml) is intentionally minimal and argparse
    covers the two subcommands with no new dependency to justify
    (Rules.md §4).
    """
    parser = argparse.ArgumentParser(
        prog="evalctl",
        description=(
            "Run and inspect evaluation suites for projects on the "
            "agentic-software-house track. Local runs never fail on "
            "scores — only on genuine execution errors."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_p = subparsers.add_parser(
        "run",
        help="Run a project's eval suite (optionally a single case).",
        description=(
            "Run the full eval suite for a project, print a human "
            "summary, and write a JSON report. Exits 0 regardless of "
            "scores on any successful run."
        ),
    )
    run_p.add_argument(
        "--config",
        type=Path,
        required=True,
        help="Path to the project's eval_config.yaml.",
    )
    run_p.add_argument(
        "--case",
        dest="case_id",
        default=None,
        metavar="ID",
        help=(
            "Run only the one named test case (debug use). Single-case "
            "runs are not persisted to history."
        ),
    )
    run_p.add_argument(
        "--out",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            "Where to write the JSON report. Defaults to the run history "
            "path under eval_runs/<project>/ (full runs only)."
        ),
    )
    run_p.add_argument(
        "--history-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="Override the run-history directory (default: eval_runs/).",
    )
    run_p.add_argument(
        "--ci",
        action="store_true",
        help=(
            "CI mode: compare this run's gated metrics against the pinned "
            "baseline and exit non-zero on regression. Not for single-case runs."
        ),
    )
    run_p.add_argument(
        "--save-baseline",
        action="store_true",
        help=(
            "Pin this run as the project's CI baseline (the pinned baseline is "
            "what --ci compares against). Use the first time, or to accept a "
            "deliberate change."
        ),
    )
    run_p.add_argument(
        "--baseline",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            "Read the comparison baseline from this JSON file instead of the "
            "pinned baseline in the history dir (CI checkout flexibility)."
        ),
    )
    run_p.add_argument(
        "--threshold",
        action="append",
        default=[],
        metavar="METRIC=DROP",
        help=(
            "Per-metric allowed movement in the worse direction before it "
            "counts as a regression (repeatable, e.g. "
            "--threshold search_precision=0.05). Default 0 for every metric."
        ),
    )

    hist_p = subparsers.add_parser(
        "history",
        help="List past run summaries for a project.",
        description=(
            "Show stored past runs for the project named by --config, "
            "oldest first, for trend-checking."
        ),
    )
    hist_p.add_argument(
        "--config",
        type=Path,
        required=True,
        help="Path to the project's eval_config.yaml (identifies the project).",
    )
    hist_p.add_argument(
        "--history-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="Override the run-history directory (default: eval_runs/).",
    )

    return parser


def _write_run_report(
    record: RunRecord, out: Path | None, history_dir: Path | None, single_case: bool
) -> Path:
    """Write the JSON report; also store full runs in history.

    Single-case runs are written to an explicit `--out` path only — never
    to history. A one-case aggregate is a debug signal, not a comparable
    run, and persisting it would let a partial run masquerade as a
    baseline later.
    """
    if out is not None:
        write_json_report(record, out)
        return out
    if single_case:
        raise HistoryError(
            "Single-case runs need an explicit --out path; they are not "
            "persisted to run history."
        )
    # For a full run with no explicit --out, the history file IS the report:
    # save_run serializes the same RunRecord JSON the report writer produces.
    if history_dir is None:
        return save_run(record)
    return save_run(record, history_dir=history_dir)


def _parse_thresholds(raw: list[str]) -> dict[str, float]:
    """Parse repeated --threshold METRIC=DROP flags into a dict.

    Raises ConfigError (which the CLI prints cleanly) on a malformed flag
    rather than letting a typo'd threshold silently widen the gate.
    """
    thresholds: dict[str, float] = {}
    for item in raw:
        name, sep, value = item.partition("=")
        if not sep or not name.strip():
            raise ConfigError(f"Malformed --threshold {item!r}: expected METRIC=DROP.")
        try:
            thresholds[name.strip()] = float(value)
        except ValueError as exc:
            raise ConfigError(
                f"--threshold value for {name.strip()!r} is not a number: {value!r}."
            ) from exc
    return thresholds


def _cmd_run(args: argparse.Namespace) -> int:
    """Execute `evalctl run`. Returns the process exit code."""
    if args.ci and args.case_id is not None:
        # A single-case aggregate has no stable denominator, so gating it
        # would compare meaningless numbers. Refuse rather than risk it.
        print(
            "evalctl: error: --ci cannot be combined with --case "
            "(single-case runs are not a valid regression signal).",
            file=sys.stderr,
        )
        return _EXIT_EXECUTION_ERROR

    try:
        thresholds = _parse_thresholds(args.threshold)
    except ConfigError as exc:
        print(f"evalctl: error: {exc}", file=sys.stderr)
        return _EXIT_EXECUTION_ERROR

    try:
        record = run_project(args.config, case_id=args.case_id)
    except (
        ConfigError,
        ScorerResolutionError,
        UnknownCaseError,
        EmptyResultSetError,
    ) as exc:
        # Every one of these is already a human-readable, actionable message
        # (PRD §6) — print it directly rather than a traceback.
        print(f"evalctl: error: {exc}", file=sys.stderr)
        return _EXIT_EXECUTION_ERROR

    print(format_human_summary(record))

    # Persist the run. Even in CI mode the run is recorded so the history
    # shows what was compared against the baseline.
    try:
        report_path = _write_run_report(
            record,
            args.out,
            args.history_dir,
            single_case=args.case_id is not None,
        )
    except HistoryError as exc:
        print(f"evalctl: error: {exc}", file=sys.stderr)
        return _EXIT_EXECUTION_ERROR
    print(f"\nReport written to: {report_path}")

    if args.save_baseline:
        try:
            baseline_path = (
                set_baseline(record)
                if args.history_dir is None
                else set_baseline(record, history_dir=args.history_dir)
            )
        except HistoryError as exc:
            print(f"evalctl: error: {exc}", file=sys.stderr)
            return _EXIT_EXECUTION_ERROR
        print(f"Pinned as CI baseline: {baseline_path}")

    if not args.ci:
        # Rules.md §13: a successful local run exits 0 no matter the scores.
        return _EXIT_OK

    # ---- CI mode: regression gating ------------------------------------
    baseline = _resolve_ci_baseline(args, record.aggregate.project)
    if isinstance(baseline, int):
        return baseline  # an error exit code already produced

    gate = check_regression(record, baseline, thresholds=thresholds)
    print("\n" + format_gate_summary(gate, record.aggregate.project))

    if gate.first_run and not args.save_baseline:
        # First-ever CI run: pass by default and pin this run as the new
        # baseline (Architecture.md §6, "CI regression check" step 5).
        try:
            baseline_path = (
                set_baseline(record)
                if args.history_dir is None
                else set_baseline(record, history_dir=args.history_dir)
            )
        except HistoryError as exc:
            print(f"evalctl: error: {exc}", file=sys.stderr)
            return _EXIT_EXECUTION_ERROR
        print(f"Established first CI baseline: {baseline_path}")

    return _EXIT_OK if gate.passed else _EXIT_REGRESSION


def _resolve_ci_baseline(
    args: argparse.Namespace, project: str
) -> RunRecord | None | int:
    """Return the baseline RunRecord for gating, None for the first run, or
    an exit code (int) when the baseline could not be loaded."""
    if args.baseline is not None:
        try:
            return load_run(args.baseline)
        except HistoryError as exc:
            print(f"evalctl: error: {exc}", file=sys.stderr)
            return _EXIT_EXECUTION_ERROR
    history_dir = args.history_dir
    return (
        get_pinned_baseline(project)
        if history_dir is None
        else get_pinned_baseline(project, history_dir=history_dir)
    )


def _cmd_history(args: argparse.Namespace) -> int:
    """Execute `evalctl history`. Returns the process exit code."""
    # Resolve the project name from the config; the config is the single
    # source of truth for which project's history to show.
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"evalctl: error: {exc}", file=sys.stderr)
        return _EXIT_EXECUTION_ERROR

    project = config.project
    history_dir = args.history_dir
    runs = (
        list_runs(project)
        if history_dir is None
        else list_runs(project, history_dir=history_dir)
    )
    baseline = (
        get_baseline(project)
        if history_dir is None
        else get_baseline(project, history_dir=history_dir)
    )

    if not runs:
        print(f"No recorded runs for project {project!r} yet.")
        return _EXIT_OK

    baseline_ts = baseline.aggregate.run_timestamp if baseline is not None else None
    print(f"Run history for {project!r} ({len(runs)} run(s), oldest first):")
    for path in runs:
        try:
            record = load_run(path)
        except HistoryError:
            # A corrupt history file shouldn't blank the whole listing —
            # surface it inline and keep going (observational command).
            print(f"  {path.name}: <unreadable>")
            continue
        agg = record.aggregate
        line = (
            f"  {path.stem}  cases={agg.total_cases} "
            f"pass={agg.pass_count} fail={agg.fail_count} "
            f"err={agg.error_count} pass_rate={agg.pass_rate:.1%}"
        )
        if baseline_ts is not None and agg.run_timestamp == baseline_ts:
            line += "  [baseline]"
        print(line)
    return _EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """Programmatic entry point. Returns the process exit code."""
    args = _build_parser().parse_args(argv)
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "history":
        return _cmd_history(args)
    # argparse's required=True on subparsers makes an unknown command a
    # parse-time SystemExit, so reaching here is unreachable; guard anyway.
    return _EXIT_EXECUTION_ERROR  # pragma: no cover


def cli() -> None:
    """Console-script body: translate the return code into process exit."""
    raise SystemExit(main())


if __name__ == "__main__":
    cli()
