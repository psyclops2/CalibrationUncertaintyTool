"""Normalize saved sample wording and coverage after checking numerical results."""
import copy

from examples.verification.check_units import require_valid_units
from examples.verification.paths import EXAMPLES
from examples.verification.sample_text import tidy_sample
from src.utils.evaluation_snapshot import EvaluationSnapshot
from src.utils.project_io import read_project, write_project


def main():
    for path in sorted(EXAMPLES.rglob('*.cutp')):
        original = read_project(path)
        project = copy.deepcopy(original)
        area = path.relative_to(EXAMPLES).parts[0]
        tidy_sample(project, area, path.stem)
        if project == original:
            continue

        before = EvaluationSnapshot(original)
        after = EvaluationSnapshot(project)
        for name in project['result_variables']:
            for point in range(project['value_count']):
                expected = before.output(name, point)
                actual = after.output(name, point)
                for metric in ('value', 'u', 'df', 'k', 'U'):
                    assert actual[metric] == expected[metric], (path, name, point, metric)
        require_valid_units(project, str(path))
        write_project(path, project)
        print(f'{path.relative_to(EXAMPLES)}: wording updated; numerical results unchanged', flush=True)


if __name__ == '__main__':
    main()

