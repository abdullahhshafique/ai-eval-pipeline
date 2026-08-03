"""Scorer resolution: turning a config's `scorer:` string into a live
Scorer instance.

This is Architecture.md §6 step 3 ("Harness Core discovers the
registered Scorer"). A project registers its Scorer by naming an import
path in its own eval_config.yaml (PRD §8, step 3) rather than adding an
entry to a central in-repo registry — that's deliberate, because
Projects 3-13 live in their own repos (PRD §5) and a central dict in
this package could never see them without importing them first.

Every failure mode here becomes a ScorerResolutionError. Rules.md §5
forbids raw external errors (ImportError, AttributeError, TypeError)
crossing a component boundary, and the CLI prints these messages
directly to the user, so each one has to name the offending path and say
what specifically was wrong with it.
"""

from __future__ import annotations

import importlib
import inspect

from eval_pipeline.core.scorer import Scorer


class ScorerResolutionError(ValueError):
    """Raised when a config's `scorer:` path can't be turned into a
    usable Scorer instance.

    Always names the import path that failed and what was wrong with it,
    so `str(exc)` is directly printable by the CLI.
    """


def resolve_scorer(import_path: str) -> Scorer:
    """Import and instantiate the Scorer named by `import_path`.

    Args:
        import_path: 'pkg.module:ClassName'. EvalConfig's validator has
            already checked the *shape* of this string at config-load
            time; this function checks that it actually resolves to
            something usable.

    Returns:
        A ready-to-use instance of the named Scorer subclass.

    Raises:
        ScorerResolutionError: for every failure mode — malformed path,
            missing module, missing attribute, target that isn't a
            Scorer subclass, or a subclass that can't be instantiated
            (e.g. it forgot to implement an abstract method).
    """
    module_name, separator, class_name = import_path.partition(":")
    if not separator or not module_name.strip() or not class_name.strip():
        raise ScorerResolutionError(
            f"Malformed scorer path {import_path!r}: expected "
            "'pkg.module:ClassName'."
        )
    module_name = module_name.strip()
    class_name = class_name.strip()

    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise ScorerResolutionError(
            f"Could not import module {module_name!r} from scorer path "
            f"{import_path!r}: {exc}"
        ) from exc

    try:
        candidate = getattr(module, class_name)
    except AttributeError as exc:
        raise ScorerResolutionError(
            f"Module {module_name!r} has no attribute {class_name!r} "
            f"(from scorer path {import_path!r})."
        ) from exc

    if not inspect.isclass(candidate):
        raise ScorerResolutionError(
            f"{import_path!r} resolved to a {type(candidate).__name__}, "
            "not a class. The scorer path must name a Scorer subclass."
        )
    if not issubclass(candidate, Scorer):
        raise ScorerResolutionError(
            f"{import_path!r} resolved to {candidate.__name__}, which is not "
            "a subclass of eval_pipeline.core.scorer.Scorer. Every project's "
            "Scorer must subclass the ABC so the harness can rely on "
            "run_case()'s safety wrapper."
        )

    try:
        return candidate()
    except TypeError as exc:
        # Most likely an abstract subclass — it declared itself a Scorer
        # but didn't implement score_case() or metric_specs. Python's own
        # message names the missing methods, so pass it through.
        raise ScorerResolutionError(
            f"Could not instantiate {candidate.__name__} (from scorer path "
            f"{import_path!r}): {exc}"
        ) from exc
    except Exception as exc:  # noqa: BLE001 - no raw error crosses this boundary
        # A Scorer's own __init__ blew up. That's a bug in the Scorer, but
        # Rules.md §5 still requires it surface as a typed harness error
        # rather than an arbitrary exception reaching the CLI.
        raise ScorerResolutionError(
            f"{candidate.__name__}.__init__() raised "
            f"{type(exc).__name__}: {exc} (from scorer path {import_path!r})."
        ) from exc
