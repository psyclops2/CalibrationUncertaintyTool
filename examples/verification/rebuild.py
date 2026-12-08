"""Rebuild the saved sample projects, or check the existing projects."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

from examples.verification.check_presentation import check as check_presentation
from examples.verification.check_units import check_samples
from examples.verification.paths import EURAMET_CG19_MODELS, EXAMPLES, ROOT
from examples.verification.sample_certificates import check_sample_certificate
from src.utils.project_io import read_project
from src.utils.value_references import is_constant_reference


def check_deliverables():
    check_samples()
    for area, count in (('ea402', 14), ('gum', 8), ('euramet', 5), ('voltage_comparison', 1)):
        projects = sorted((EXAMPLES / area / 'projects').glob('*.cutp'))
        assert len(projects) == count, (area, len(projects))
        for path in projects:
            project = read_project(path)
            assert project['model_notation'] == 'workbench', path
            assert project['result_variables'], path
            refs = project.get('value_references') or {}
            assert all('parameter_setup' in rule for rule in refs.get('rules', {}).values()), path
            assert all(entry.get('parameter_owner') or is_constant_reference(refs, ident)
                       for ident, entry in refs.get('values', {}).items()), path
            if area == 'euramet' and path.stem in EURAMET_CG19_MODELS:
                assert len(project['image_assets']) >= 2, path
            check_sample_certificate(path, project)
        print(f'{area}: {count} .cutp projects checked', flush=True)

    for path in EXAMPLES.rglob('*.md'):
        content = path.read_text(encoding='utf-8')
        for link in re.findall(r'(?<!!)\[[^\]]*\]\(([^)]+)\)', content):
            if ':' not in link and not link.startswith('#'):
                assert (path.parent / link.split('#')[0]).exists(), (path, link)
    check_presentation()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-only', action='store_true')
    args = parser.parse_args()
    if not args.check_only:
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONUTF8='1')
        subprocess.run([sys.executable, '-m', 'src.i18n.generate_translations'], cwd=ROOT, env=env, check=True)
        modules = (
            'ea402.verify_improvements', 'ea402.verify_references', 'gum.verify_workflow',
            'euramet.build_cg19', 'euramet.build_cg21', 'voltage_comparison.build_sample',
            'check_formula_ui', 'audit_numerics', 'diagnose_sources',
        )
        for module in modules:
            subprocess.run([sys.executable, '-m', f'examples.verification.{module}'], cwd=ROOT, env=env, check=True)
    check_deliverables()


if __name__ == '__main__':
    main()

