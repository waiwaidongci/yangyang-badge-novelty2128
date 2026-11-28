"""Build the retest handoff with original readings, shares, and quota usage."""

from collections import Counter

from .settings import FIELDS

PART_COLUMNS = ['part_id', 'bench_lot', 'clip_variant', *FIELDS, 'score', 'share', 'alpha',
                'quota_used', 'shift_remaining', 'nearest_part', 'nearest_distance',
                'neighbors', 'action', 'reason']
CALIBRATION_COLUMNS = ['clip_variant', 'reference_rows', 'calibration_rows', 'alpha',
                       'calibration_floor_share']
DIAGNOSTIC_COLUMNS = ['part_id', 'clip_variant', 'score', 'calibration_rows', 'share',
                      'alpha', 'would_recall']


def table(key, title, columns, rows):
    return {'key': key, 'title': title, 'columns': columns,
            'rows': [{column: round(row[column], 8) if isinstance(row[column], float) else row[column]
                      for column in columns} for row in rows]}


def series_summary(models, calibrations, alpha):
    return [{'clip_variant': name, 'reference_rows': len(models[name].ids),
             'calibration_rows': len(calibrations[name].scores), 'alpha': alpha,
             # 1/(n+1): the smallest share this variant's calibration can yield.
             'calibration_floor_share': 1 / (len(calibrations[name].scores) + 1)}
            for name in sorted(calibrations)]


def build_report(items, diagnostic, models, calibrations, allowance, options):
    counts = Counter(row['action'] for row in items)
    used = round(max(0.0, sum(row['quota_used'] for row in items)), 8)
    remaining = round(allowance.remaining, 8)
    flagged = [{**row, 'alpha': options.alpha,
                'share': calibrations[row['clip_variant']].share(row['score'])
                if row['clip_variant'] in calibrations else None,
                'would_recall': 1 if row['clip_variant'] in calibrations
                and calibrations[row['clip_variant']].share(row['score']) <= options.alpha else 0}
               for row in diagnostic]
    return {
        'summary': f'{len(items)} 件返回证件夹滑扣完成分流，{counts["retest"]} 件叫回，'
                   f'{counts["manual"]} 件转人工，{counts["record"]} 件留档；'
                   f'本批扣额 {used:.3f}，当班余量 {remaining:.3f}／{allowance.limit:.3f}。',
        'metrics': {'已校准夹体版型': len(calibrations), '叫回复测': counts['retest'],
                    '人工核对': counts['manual'], '范围内留档': counts['record'],
                    '单件扣额': options.alpha, '当班额度': allowance.limit,
                    '本批扣额': used, '当班剩余额度': remaining},
        'warnings': ['共形占比用于安排人工复测；每次叫回占用单件误叫回额度，超出当班额度的件转人工。'],
        'tables': [
            table('badge_retest', '证件夹滑扣复测交接', PART_COLUMNS, items),
            table('series_calibration', '夹体版型校准', CALIBRATION_COLUMNS,
                  series_summary(models, calibrations, options.alpha)),
            table('calibration_parts', '独立校准测件分数', DIAGNOSTIC_COLUMNS, flagged),
        ],
    }
