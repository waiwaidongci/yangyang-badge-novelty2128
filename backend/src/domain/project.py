"""Assemble reference, calibration, and pending steps for a worker run.

Scoring is split from allocation so the worker can compute novelty purely, then
take the shift allowance and commit the recall decisions under a row lock.
"""

from dataclasses import dataclass

from .calibration import calibrate
from .decisions import allocate, score_pending
from .fixtures import demo_rows
from .novelty import fit_models
from .quota import Allowance
from .records import normalize_rows
from .reports import build_report
from .settings import SPEC, Options, parse_options

__all__ = ['Allowance', 'Options', 'Prepared', 'SPEC', 'analyze', 'demo_rows',
           'normalize_rows', 'parse_options', 'prepare', 'finalize']


@dataclass
class Prepared:
    """Everything scored before any allowance is touched."""

    options: Options
    models: dict
    calibrations: dict
    diagnostic: list
    scored: list


def prepare(rows, settings):
    options = parse_options(settings)
    validated = normalize_rows(rows)
    models = fit_models([row for row in validated if row['partition'] == 'reference'], options.nu)
    calibrations, diagnostic = calibrate(
        [row for row in validated if row['partition'] == 'calibration'], models)
    scored = score_pending([row for row in validated if row['partition'] == 'pending'],
                           models, calibrations)
    return Prepared(options, models, calibrations, diagnostic, scored)


def finalize(prepared, allowance):
    items = allocate(prepared.scored, allowance, prepared.options)
    return build_report(items, prepared.diagnostic, prepared.models, prepared.calibrations,
                        allowance, prepared.options)


def analyze(rows, settings, allowance=None):
    """Pure convenience path: score and allocate against a fresh (or given) allowance."""
    prepared = prepare(rows, settings)
    return finalize(prepared, allowance or Allowance(prepared.options.budget))
