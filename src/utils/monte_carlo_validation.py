"""Scalar MCM intervals and GUM validation (JCGM 101:2008, 7.7, 7.9, 8).

The adaptive test uses independent, equally sized batches, not differences
between successive cumulative estimates. All four statistics of the selected
interval must meet delta/5 before the endpoint comparison can be favourable.
"""
import hashlib
import json
import math
from decimal import Decimal

import numpy as np


def numerical_tolerance(uncertainty, digits=1):
    """Half a unit in the last retained significant decimal place (7.9.2)."""
    if digits not in (1, 2):
        raise ValueError('Significant digits must be 1 or 2')
    if not math.isfinite(uncertainty) or uncertainty <= 0:
        return None
    rounded = Decimal(format(uncertainty, f'.{digits - 1}e'))
    result = float(Decimal('0.5').scaleb(rounded.adjusted() - digits + 1))
    return result if math.isfinite(result) and result > 0 else None


def coverage_intervals(samples, probability):
    """Order-statistic equal-tail and shortest *contiguous* intervals (7.7.2).

    q = nearest integer to p*M; JCGM's one-based r is converted explicitly.
    For samples too small to resolve both tails, the full range is returned;
    such an incomplete batch cannot establish adaptive stability.
    """
    if not math.isfinite(probability) or not 0 < probability < 1:
        raise ValueError('Coverage probability must be between 0 and 1')
    values = np.sort(np.asarray(samples, dtype=float).reshape(-1))
    if values.size < 2 or not np.all(np.isfinite(values)):
        raise ValueError('At least two finite samples are required')
    q = min(values.size - 1, max(1, int(math.floor(probability * values.size + .5))))
    r = max(1, (values.size - q + 1) // 2)
    equal_tail = [float(values[r - 1]), float(values[r + q - 1])]
    start = int(np.argmin(values[q:] - values[:-q]))
    shortest = [float(values[start]), float(values[start + q])]
    return {'equal_tail': equal_tail, 'shortest': shortest}


def summarize(samples, probability):
    intervals = coverage_intervals(samples, probability)
    return dict(mean=float(np.mean(samples)), u=float(np.std(samples, ddof=1)),
                intervals=intervals, minimum=float(np.min(samples)), maximum=float(np.max(samples)))


def run_monte_carlo(sample, *, probability=.95, interval='equal_tail', max_trials=100000,
                    adaptive=True, digits=1, tolerance=None, progress=None):
    """Run sampling in batches; progress(count, limit) may return False to cancel.

    A partial last batch contributes to the final distribution but never to the
    batch stability statistic. Non-finite model values make validation pending.
    The returned samples are for plotting and are kept out of saved records.
    """
    if interval not in ('equal_tail', 'shortest'):
        raise ValueError('Unknown interval type')
    if not math.isfinite(probability) or not 0 < probability < 1:
        raise ValueError('Coverage probability must be between 0 and 1')
    if type(max_trials) is not int or max_trials < 2:
        raise ValueError('At least two trials are required')
    if digits not in (1, 2):
        raise ValueError('Significant digits must be 1 or 2')
    if tolerance is not None and (not math.isfinite(tolerance) or tolerance <= 0):
        raise ValueError('Numerical tolerance must be finite and positive')
    batch_size = max(10000, math.ceil(100 / (1 - probability)))
    chunks, statistics, history = [], [], []
    requested = invalid = count = 0
    pooled_mean = pooled_m2 = 0.
    stable = False
    reason = 'max_trials' if adaptive else 'fixed_trials'
    delta = tolerance
    twice_se = None
    while requested < max_trials:
        if progress is not None and progress(requested, max_trials) is False:
            reason = 'cancelled'
            break
        size = min(batch_size if adaptive else max_trials, max_trials - requested)
        raw = np.asarray(sample(size)).reshape(-1)
        if raw.size != size or np.iscomplexobj(raw):
            raise ValueError('Model must return one real output per trial')
        raw = raw.astype(float, copy=False)
        requested += size
        finite = raw[np.isfinite(raw)]
        invalid += size - finite.size
        if finite.size:
            chunks.append(finite)
            batch_mean = float(np.mean(finite))
            batch_m2 = float(np.sum((finite - batch_mean) ** 2))
            difference = batch_mean - pooled_mean
            new_count = count + finite.size
            pooled_m2 += batch_m2 + difference ** 2 * count * finite.size / new_count
            pooled_mean += difference * finite.size / new_count
            count = new_count
        pooled_u = math.sqrt(pooled_m2 / (count - 1)) if count > 1 else 0.
        delta = tolerance if tolerance is not None else numerical_tolerance(pooled_u, digits)
        if adaptive and size == batch_size and finite.size == size:
            result = summarize(finite, probability)
            statistics.append([result['mean'], result['u'], *result['intervals'][interval]])
            if len(statistics) >= 2:
                twice_se = 2 * np.std(statistics, axis=0, ddof=1) / math.sqrt(len(statistics))
                stable = bool(not invalid and delta is not None and np.all(twice_se <= delta / 5))
        history.append(dict(trials=requested, batches=len(statistics), tolerance=delta,
                            twice_standard_errors=None if twice_se is None else twice_se.tolist()))
        if stable:
            reason = 'stable'
            break
    if invalid:
        stable = False
        reason = 'invalid_samples'
    if count < 2:
        return dict(samples=np.asarray([], dtype=float), summary=None, stable=False,
                    reason=reason, trials=requested, finite_samples=count, invalid_samples=invalid,
                    batch_size=batch_size, batches=len(statistics), tolerance=delta,
                    mc_tolerance=None if delta is None else delta / 5, history=history,
                    twice_standard_errors=None)
    samples = chunks[0] if len(chunks) == 1 else np.concatenate(chunks)
    summary = summarize(samples, probability)
    if not all(math.isfinite(summary[key]) for key in ('mean', 'u')):
        raise ValueError('Model output statistics are not finite')
    return dict(samples=samples, summary=summary, stable=stable, reason=reason,
                trials=requested, finite_samples=count, invalid_samples=invalid,
                batch_size=batch_size, batches=len(statistics), tolerance=delta,
                mc_tolerance=None if delta is None else delta / 5, history=history,
                twice_standard_errors=None if twice_se is None else twice_se.tolist())


def gum_result(project, output, point, probability):
    """Calculate first-order GUM with unrounded df and the selected probability.

    The project's ordinary reporting coverage policy is left untouched.
    """
    from .coverage import student_factor
    from .evaluation_snapshot import EvaluationSnapshot
    result = EvaluationSnapshot(project).output(output, point)
    df = result['df']
    k = None if df is None else student_factor(float(df), probability)
    bounds = None if k is None else [result['value'] - k * result['u'], result['value'] + k * result['u']]
    return dict(mean=result['value'], u=result['u'], df=None if df is None else str(df),
                k=k, interval=bounds, probability=probability, method='student')


def compare(gum, simulation, interval, sampling_consistent=True):
    summary = simulation['summary']
    bounds = None if summary is None else summary['intervals'][interval]
    differences = None
    if gum.get('interval') is not None and bounds is not None:
        differences = [abs(a - b) for a, b in zip(gum['interval'], bounds)]
    delta = simulation['tolerance']
    status = 'pending'
    if simulation['stable'] and sampling_consistent and differences is not None and delta is not None:
        status = 'within_tolerance' if all(d <= delta for d in differences) else 'outside_tolerance'
    reason = simulation['reason']
    if not sampling_consistent:
        reason = 'correlation_model'
    if gum.get('interval') is None:
        reason = 'gum_unavailable'
    return dict(status=status, endpoint_differences=differences, interval=interval,
                reason=reason)


def input_fingerprint(project):
    """Exclude document metadata and selections, include all model inputs."""
    keys = ('last_equation', 'model_notation', 'model_functions', 'variables', 'result_variables', 'value_names',
            'variable_values', 'correlation_coefficients', 'regressions', 'measurement_tables',
            'value_references')
    content = json.dumps({key: project.get(key) for key in keys}, sort_keys=True,
                         ensure_ascii=False, default=str)
    return hashlib.sha256(content.encode('utf-8')).hexdigest()
