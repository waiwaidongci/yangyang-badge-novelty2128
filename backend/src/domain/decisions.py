"""Score pending parts, then allocate their recall decisions under a shift budget."""

from .quota import EPSILON

MISSING_MODEL = '缺少同系列参考样本'
SHORT_CALIBRATION = '独立校准件不足'
SHORT_ALLOWANCE = '当班误叫回额度不足'
RECALL_REASON = '共形占比不高于单件扣额'
RETAIN_REASON = '共形占比高于单件扣额'
ORDER = {'retest': 0, 'manual': 1, 'record': 2}


def _readings(part):
    return {'part_id': part['part_id'], 'bench_lot': part['bench_lot'],
            'partition': part['partition'], 'clip_variant': part['clip_variant'],
            'stroke_mm': part['stroke_mm'], 'slide_force_n': part['slide_force_n'],
            'settle_ms': part['settle_ms'], 'guide_gap_mm': part['guide_gap_mm']}


def score_pending(rows, models, calibrations):
    """Attach each pending part's novelty score, conformal share, and nearest donor."""
    scored = []
    for part in sorted(rows, key=lambda row: row['part_id']):
        model, calibration = models.get(part['clip_variant']), calibrations.get(part['clip_variant'])
        if model is None or calibration is None:
            scored.append({**_readings(part), 'score': None, 'share': None,
                           'nearest_part': None, 'nearest_distance': None, 'neighbors': 0,
                           'blocked': MISSING_MODEL if model is None else SHORT_CALIBRATION})
            continue
        score = float(model.score([part])[0])
        distance, nearest, support = model.references([part])[0]
        scored.append({**_readings(part), 'score': score, 'share': calibration.share(score),
                       'nearest_part': nearest, 'nearest_distance': distance,
                       'neighbors': support, 'blocked': None})
    return scored


def allocate(scored, allowance, options):
    """Pre-deduct ``alpha`` per part and recall only when share <= alpha.

    The allowance is mutated in place.  Every part first reserves one share;
    only a recall keeps it, every other outcome gives it back.
    """
    items = []
    for row in scored:
        base = {**row, 'alpha': options.alpha, 'shift_budget': allowance.limit}
        base.pop('blocked', None)
        if row['share'] is None:
            items.append({**base, 'action': 'manual', 'quota_used': 0.0,
                          'shift_remaining': allowance.remaining, 'reason': row['blocked']})
            continue
        if not allowance.grant(options.alpha):
            items.append({**base, 'action': 'manual', 'quota_used': 0.0,
                          'shift_remaining': allowance.remaining, 'reason': SHORT_ALLOWANCE})
            continue
        if row['share'] <= options.alpha + EPSILON:
            action, reason, used = 'retest', RECALL_REASON, options.alpha
        else:
            allowance.refund(options.alpha)
            action, reason, used = 'record', RETAIN_REASON, 0.0
        items.append({**base, 'action': action, 'quota_used': used,
                      'shift_remaining': allowance.remaining, 'reason': reason})
    return sorted(items, key=lambda row: (ORDER[row['action']], row['part_id']))
