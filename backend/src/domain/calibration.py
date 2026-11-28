"""Score calibration parts so pending parts get a same-variant conformal share."""

from dataclasses import dataclass

from .novelty import by_series

MIN_CALIBRATION = 10


@dataclass(frozen=True)
class Calibration:
    """Frozen scores of one variant's independent calibration parts."""

    scores: tuple

    def share(self, score):
        """Upper-tail conformal share ``(1 + #{cal >= score}) / (n + 1)``.

        Both the numerator and the denominator gain one so a score above every
        calibration part still gets a positive share instead of zero, and the
        share is never below ``1 / (n + 1)``.
        """
        exceed = sum(1 for item in self.scores if item >= score)
        return (exceed + 1) / (len(self.scores) + 1)


def calibrate(rows, models):
    calibrations, diagnostic = {}, []
    for series, samples in sorted(by_series(rows).items()):
        if series not in models or len(samples) < MIN_CALIBRATION:
            continue
        scores = tuple(float(score) for score in models[series].score(samples))
        calibrations[series] = Calibration(scores)
        diagnostic.extend({'part_id': row['part_id'], 'clip_variant': series, 'score': score,
                           'calibration_rows': len(scores)}
                          for row, score in zip(samples, scores))
    if not calibrations:
        raise ValueError(f'至少一个已建模系列须有 {MIN_CALIBRATION} 条独立校准记录')
    return calibrations, diagnostic
