from pathlib import Path
import pytest

from examples.verification.check_units import require_valid_units, check_samples
from src.utils.project_io import read_project


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'
PROJECTS = sorted(EXAMPLES.rglob('*.cutp'))
assert PROJECTS, 'The sample unit check must not pass without checking projects'


@pytest.mark.parametrize('path', PROJECTS, ids=[str(p.relative_to(EXAMPLES)) for p in PROJECTS])
def test_every_distributed_sample_has_valid_units_and_equation_dimensions(path):
    report = require_valid_units(read_project(path), str(path))
    assert report.error_count == 0 and report.warn_count == 0


@pytest.mark.parametrize('units', [('m', 'kg'), ('m', 'unknown'), ('m', '')])
def test_sample_gate_rejects_mismatches_unknown_units_and_unresolved_units(units):
    project = dict(variables=['y', 'x'], result_variables=['y'], last_equation='y = x',
                   variable_values={'y': {'unit': units[0]}, 'x': {'unit': units[1]}})
    with pytest.raises(ValueError, match='unit validation failed'):
        require_valid_units(project)


def test_sample_gate_cannot_succeed_without_any_projects(tmp_path):
    with pytest.raises(ValueError, match='No sample projects'):
        check_samples(tmp_path)
