"""Sample wording and coverage cleanup must preserve calculation behavior."""
import copy
from pathlib import Path

import pytest

from examples.verification.sample_text import tidy_sample
from src.utils.evaluation_snapshot import EvaluationSnapshot
from src.utils.project_io import read_project


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'
PROJECTS = sorted(EXAMPLES.rglob('*.cutp'))


@pytest.mark.parametrize('path', PROJECTS, ids=lambda p: p.stem)
def test_saved_samples_are_clean_and_cleanup_is_idempotent(path):
    project = read_project(path)
    original = copy.deepcopy(project)
    tidy_sample(project, path.relative_to(EXAMPLES).parts[0], path.stem)
    assert project == original
    snapshot = EvaluationSnapshot(project)
    for name in project['result_variables']:
        policy = project['variable_values'][name].get('coverage', {})
        if policy.get('method') != 'manual':
            assert 'note' not in policy
        if policy.get('method') == 'manual' and float(policy['k']) == 2:
            assert any(snapshot.output(name, i)['df'] < 10
                       for i in range(len(project['value_names'])))


@pytest.mark.parametrize('df,expected', [(9, 'manual'), (10, 'legacy')])
def test_manual_k_two_switch_requires_all_points_to_have_sufficient_df(monkeypatch, df, expected):
    project = read_project(EXAMPLES / 'voltage_comparison/projects/voltage_comparison.cutp')
    project['variable_values']['V']['coverage'] = {'method': 'manual', 'k': '2'}

    class Snapshot:
        def __init__(self, project):
            pass

        def output(self, name, point):
            return {'df': df if point == 2 else 100, 'k': 2}

    monkeypatch.setattr('examples.verification.sample_text.EvaluationSnapshot', Snapshot)
    tidy_sample(project, 'voltage_comparison', 'voltage_comparison')
    assert project['variable_values']['V']['coverage']['method'] == expected


def test_explicit_probability_and_non_two_source_coefficients_are_preserved():
    for area, key, name in [('gum', 'H1', 'l'), ('ea402', 'S10', 'ex')]:
        path = EXAMPLES / area / 'projects' / (key + '.cutp')
        project = read_project(path)
        before = copy.deepcopy(project['variable_values'][name]['coverage'])
        tidy_sample(project, area, key)
        assert project['variable_values'][name]['coverage'] == before
