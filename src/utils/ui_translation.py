"""Shared translations for the optional model-evaluation workflow UI."""
import sys


def tr_ui(source):
    # Only fixed application text belongs here; never pass model/user text.
    qt_core = sys.modules.get('PySide6.QtCore')
    return qt_core.QCoreApplication.translate('WorkflowUI', source) if qt_core else source
