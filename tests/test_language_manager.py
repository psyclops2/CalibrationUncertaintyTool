import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QLocale
from PySide6.QtWidgets import QApplication

from src.utils.config_loader import ConfigLoader
from src.utils.language_manager import LanguageManager
from src.utils.translation_keys import MENU_FILE
from src.utils.ui_translation import tr_ui


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    repo_config = Path(__file__).resolve().parents[1] / "config.ini"
    temp_config = tmp_path / "config.ini"
    shutil.copy2(repo_config, temp_config)
    monkeypatch.setattr("src.utils.language_manager.ConfigLoader", lambda: ConfigLoader(str(temp_config)))
    return temp_config


def test_builtin_translations_work_without_qm_files(qapp, isolated_config, monkeypatch):
    monkeypatch.setattr("os.path.exists", lambda path: False if str(path).endswith(".qm") else True)
    manager = LanguageManager()
    try:
        assert manager.change_language("en") is True
        assert manager.load_language() is True
        assert QCoreApplication.translate("MainWindow", MENU_FILE) == "File"
        assert tr_ui("参照値") == "Reference value"
        assert QCoreApplication.translate("MainWindow", "__UNTRANSLATED_KEY__") == "__UNTRANSLATED_KEY__"

        assert manager.change_language("ja") is True
        assert manager.load_language() is True
        assert QCoreApplication.translate("MainWindow", MENU_FILE) == "ファイル"
        assert tr_ui("参照値") == "参照値"
    finally:
        QCoreApplication.removeTranslator(manager.translator)


def test_change_language_and_toggle_system_locale_update_state(qapp, isolated_config, monkeypatch):
    manager = LanguageManager()
    try:
        assert manager.change_language("en") is True
        assert manager.current_language == "en"
        assert manager.get_locale().language() == QLocale("en").language()
        assert manager.load_language() is True
        assert QCoreApplication.translate("MainWindow", MENU_FILE) == "File"

        assert manager.change_language("ja") is True
        assert manager.current_language == "ja"
        assert manager.get_locale().language() == QLocale("ja").language()
        assert manager.load_language() is True
        assert QCoreApplication.translate("MainWindow", MENU_FILE) == "ファイル"

        monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("en_US")))
        assert manager.toggle_system_locale(True) is True
        assert manager.current_language == "en"
        assert manager.get_locale().language() == QLocale("en").language()

        assert manager.toggle_system_locale(False) is True
        assert manager.current_language == "ja"
        assert manager.get_locale().language() == QLocale("ja").language()
    finally:
        QCoreApplication.removeTranslator(manager.translator)
