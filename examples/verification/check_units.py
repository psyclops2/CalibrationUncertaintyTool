"""Check the units and equation dimensions of every saved sample.

No computed results are written into the sample projects. A warning or error
fails the check, so an unresolved unit cannot be reported as a valid sample.
"""
from pathlib import Path
from types import SimpleNamespace

from examples.verification.paths import EXAMPLES

from src.utils.project_io import read_project
from src.utils.unit_validator import STATUS_OK, validate_main_window_units


def require_valid_units(project, label='sample'):
    report = validate_main_window_units(SimpleNamespace(**project))
    issues = []
    for item in report.variable_items:
        if item.status != STATUS_OK:
            issues.append(f'{item.status}: {item.name} [{item.unit}]: {item.message}')
    for item in report.equation_items:
        if item.status != STATUS_OK:
            issues.append(f'{item.status}: {item.equation}: {item.message}')
    if issues:
        raise ValueError(f'{label}: unit validation failed\n' + '\n'.join(issues))
    return report


def check_samples(directory=None):
    directory = Path(directory) if directory is not None else EXAMPLES
    paths = sorted(directory.rglob('*.cutp'))
    if not paths:
        raise ValueError(f'No sample projects found in {directory}')
    for path in paths:
        report = require_valid_units(read_project(path), str(path.relative_to(directory)))
        print(f'{path.relative_to(directory)}: units OK ({report.ok_count} checks)', flush=True)
    print(f'{len(paths)} sample projects: no unit errors or warnings', flush=True)


if __name__ == '__main__':
    check_samples()
