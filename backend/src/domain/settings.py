"""Instruments, input limits, and the slide-lock model contract."""

from dataclasses import dataclass

FIELDS = {'stroke_mm': (0, 20), 'slide_force_n': (0, 32), 'settle_ms': (0, 500), 'guide_gap_mm': (0, 4)}
PARTITIONS = ('reference', 'calibration', 'pending')
COLUMNS = ['part_id', 'bench_lot', 'partition', 'clip_variant', *FIELDS]
PARAMETERS = [
    {'key': 'nu', 'label': '核边界 ν', 'min': 0.05, 'max': 0.40, 'default': 0.12, 'step': 0.01},
    {'key': 'false_recall_alpha', 'label': '单件误叫回额度', 'min': 0.001, 'max': 0.20,
     'default': 0.05, 'step': 0.001},
    {'key': 'false_recall_budget', 'label': '当班误叫回额度', 'min': 0.01, 'max': 1.00,
     'default': 0.20, 'step': 0.01},
]
# Kept only so older clients that still send the former fixed quantile keep
# working; the decision rule no longer uses it.
RETIRED = {'reference_quantile': (0.0, 1.0)}
SPEC = {
    'title': '展会周转证件夹滑扣回库复测',
    'dataset_name': '回展仓 WK-48 证件夹滑扣测力记录',
    'description': '按夹体版型拟合一类 SVM，用同版型独立校准件计算共形占比，并按当班误叫回额度逐件预扣。',
    'columns': COLUMNS,
    'settings': PARAMETERS,
    'partitions': list(PARTITIONS),
}


@dataclass(frozen=True)
class Options:
    """Validated run parameters shared by the pure domain and the worker."""

    nu: float
    alpha: float
    budget: float


def parse_options(values):
    defined = {param['key'] for param in PARAMETERS}
    if values.keys() - defined - set(RETIRED):
        raise ValueError('发现未定义的误叫回筛查参数')
    for key, (low, high) in RETIRED.items():
        value = values.get(key)
        if value is not None and (type(value) not in (int, float) or not low <= value <= high):
            raise ValueError(f'{key} 超出范围')
    resolved = []
    for param in PARAMETERS:
        value = values.get(param['key'], param['default'])
        if type(value) not in (int, float) or not param['min'] <= value <= param['max']:
            raise ValueError(f"{param['label']} 超出范围")
        resolved.append(value)
    return Options(*resolved)
