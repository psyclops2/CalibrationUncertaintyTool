import copy
from statistics import NormalDist

import numpy as np
import pytest

from src.utils.monte_carlo_validation import (
    compare, coverage_intervals, gum_result, input_fingerprint,
    numerical_tolerance, run_monte_carlo,
)


def project(equation='Y=x'):
    return dict(last_equation=equation, variables=['Y', 'x'], result_variables=['Y'],
                value_names=['P1', 'P2'], variable_values={
                    'Y': dict(type='result', coverage={'method': 'manual', 'k': 2, 'note': 'original'}, values=[{}, {}]),
                    'x': dict(type='A', distribution='NORMAL_DISTRIBUTION', values=[
                        dict(evaluation_mode='summary', central_value='0', standard_uncertainty='1', degrees_of_freedom='inf'),
                        dict(evaluation_mode='summary', central_value='10', standard_uncertainty='.1', degrees_of_freedom='9')])})


@pytest.mark.parametrize('u,digits,expected', [(.00035, 2, .000005), (.00035, 1, .00005),
                                             (2, 1, .5), (.1, 2, .005), (.0999, 1, .05),
                                             (9.999, 2, .5), (0, 1, None)])
def test_tolerance_uses_retained_significant_decimal_place(u, digits, expected):
    assert numerical_tolerance(u, digits) == expected


def test_jcgm_order_statistics_and_shortest_interval():
    intervals = coverage_intervals(np.arange(1000), .95)
    assert intervals['equal_tail'] == [24, 974]
    assert intervals['shortest'] == [0, 950]
    # For a monotone decreasing density, the shortest interval starts near zero.
    values = -np.log1p(-np.linspace(0, .99999, 100000))
    intervals = coverage_intervals(values, .95)
    assert intervals['shortest'][0] == 0
    assert intervals['shortest'][1] == pytest.approx(-np.log(.05), abs=.002)
    assert np.diff(intervals['shortest'])[0] < np.diff(intervals['equal_tail'])[0]


def test_normal_model_stabilizes_and_validates_the_actual_gum_interval():
    rng = np.random.default_rng(241)
    simulation = run_monte_carlo(lambda n: rng.normal(size=n), max_trials=1000000, tolerance=.1)
    gum = gum_result(project(), 'Y', 0, .95)
    assert gum['interval'] == pytest.approx([-1.95996398454, 1.95996398454])
    assert simulation['stable'] and simulation['trials'] < 1000000
    assert simulation['summary']['mean'] == pytest.approx(0, abs=.02)
    assert simulation['summary']['u'] == pytest.approx(1, abs=.02)
    assert all(v <= .02 for v in simulation['twice_standard_errors'])
    assert compare(gum, simulation, 'equal_tail')['status'] == 'within_tolerance'
    assert simulation['history'][-1]['trials'] == simulation['trials']
    # JCGM 101's additive normal example: u=2.0, two significant digits,
    # delta=.05, and an approximately [-3.92, 3.92] coverage interval.
    auto_rng = np.random.default_rng(211)
    automatic = run_monte_carlo(lambda n: auto_rng.normal(scale=2, size=n),
                                max_trials=2000000, digits=2)
    assert automatic['stable'] and automatic['tolerance'] == .05
    assert automatic['mc_tolerance'] == .01
    assert automatic['summary']['intervals']['equal_tail'] == pytest.approx([-3.91993, 3.91993], abs=.05)


def test_exponential_nonlinearity_fails_validation_and_has_a_shorter_asymmetric_interval():
    rng = np.random.default_rng(927)
    simulation = run_monte_carlo(lambda n: np.exp(rng.normal(size=n)),
                                 max_trials=1000000, tolerance=.5, interval='shortest')
    gum = gum_result(project('Y=exp(x)'), 'Y', 0, .95)
    assert simulation['stable']
    assert simulation['summary']['mean'] == pytest.approx(np.exp(.5), rel=.02)
    intervals = simulation['summary']['intervals']
    assert np.diff(intervals['shortest'])[0] < np.diff(intervals['equal_tail'])[0]
    assert compare(gum, simulation, 'shortest')['status'] == 'outside_tolerance'


def test_stability_uses_independent_batch_mean_standard_errors():
    rng = np.random.default_rng(28)
    batches = [rng.normal(loc=v, size=10000) for v in (-.03, .04, -.02)]
    batch_iterator = iter(batches)
    result = run_monte_carlo(lambda n: next(batch_iterator), max_trials=30000, tolerance=1e-12)
    statistics = []
    for values in batches:
        statistics.append([np.mean(values), np.std(values, ddof=1), *coverage_intervals(values, .95)['equal_tail']])
    expected = 2 * np.std(statistics, axis=0, ddof=1) / np.sqrt(3)
    assert result['twice_standard_errors'] == pytest.approx(expected)
    assert not result['stable'] and result['reason'] == 'max_trials'


def test_fixed_trials_partial_batches_and_cancellation_never_claim_validation():
    rng = np.random.default_rng(40)
    gum = gum_result(project(), 'Y', 0, .95)
    for options in (dict(adaptive=False, max_trials=20000), dict(max_trials=15000),
                    dict(max_trials=100000, progress=lambda count, limit: count < 10000)):
        simulation = run_monte_carlo(lambda n: rng.normal(size=n), tolerance=1e-12, **options)
        assert not simulation['stable']
        assert compare(gum, simulation, 'equal_tail')['status'] == 'pending'
    assert simulation['reason'] == 'cancelled' and simulation['trials'] == 10000
    cancelled = run_monte_carlo(lambda n: pytest.fail('must not sample'), progress=lambda *args: False)
    assert cancelled['summary'] is None and cancelled['reason'] == 'cancelled'


def test_nonfinite_outputs_are_recorded_and_prevent_validation():
    def sample(n):
        values = np.linspace(0, 1, n)
        values[0] = np.nan
        return values
    simulation = run_monte_carlo(sample, max_trials=20000, tolerance=10)
    assert simulation['invalid_samples'] == 2 and simulation['finite_samples'] == 19998
    assert simulation['reason'] == 'invalid_samples' and not simulation['stable']


@pytest.mark.parametrize('probability', [.95, .9545, .99])
def test_selected_probability_and_each_points_df_are_used_without_changing_coverage(probability):
    original = project()
    before = copy.deepcopy(original)
    normal = gum_result(original, 'Y', 0, probability)
    finite_df = gum_result(original, 'Y', 1, probability)
    assert normal['k'] == pytest.approx(NormalDist().inv_cdf((1 + probability) / 2))
    assert finite_df['k'] > normal['k']
    assert finite_df['interval'] == pytest.approx([10 - finite_df['k'] * .1, 10 + finite_df['k'] * .1])
    assert original == before


def test_endpoint_comparison_requires_both_ends_within_tolerance_including_equality():
    simulation = dict(summary={'intervals': {'equal_tail': [1.25, 2.5]}}, tolerance=.25,
                      stable=True, reason='stable')
    assert compare({'interval': [1., 2.25]}, simulation, 'equal_tail')['status'] == 'within_tolerance'
    assert compare({'interval': [1., 2.]}, simulation, 'equal_tail')['status'] == 'outside_tolerance'
    assert compare({'interval': None}, simulation, 'equal_tail')['status'] == 'pending'
    guarded = compare({'interval': [1., 2.25]}, simulation, 'equal_tail', sampling_consistent=False)
    assert guarded['status'] == 'pending' and guarded['reason'] == 'correlation_model'


def test_zero_uncertainty_requires_manual_tolerance_and_can_then_stabilize():
    automatic = run_monte_carlo(lambda n: np.zeros(n), max_trials=20000)
    assert not automatic['stable'] and automatic['tolerance'] is None
    explicit = run_monte_carlo(lambda n: np.zeros(n), max_trials=20000, tolerance=.001)
    assert explicit['stable'] and explicit['summary']['intervals']['equal_tail'] == [0, 0]


def test_model_fingerprint_ignores_document_and_selection_but_detects_model_edits():
    original = project()
    fingerprint = input_fingerprint(original)
    original.update(current_value_index=1, document_info={'description': 'changed'})
    assert input_fingerprint(original) == fingerprint
    original['variable_values']['x']['values'][0]['central_value'] = '2'
    assert input_fingerprint(original) != fingerprint


@pytest.mark.parametrize('options', [dict(probability=1), dict(tolerance=0), dict(tolerance=float('nan')),
                                    dict(digits=0), dict(interval='unknown')])
def test_invalid_conditions_are_rejected(options):
    with pytest.raises(ValueError):
        run_monte_carlo(lambda n: np.zeros(n), **options)
