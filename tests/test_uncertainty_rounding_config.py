from __future__ import annotations

import os
import shutil
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import src.utils.config_loader as config_loader
import src.utils.number_formatter as number_formatter
from src.utils.config_loader import ConfigLoader, use_calculation_config


class TestUncertaintyRoundingConfig(unittest.TestCase):
    def test_config_inline_comment_stripped_for_rounding_mode(self):
        test_dir = Path(__file__).resolve().parent / f"tmp_uncertainty_rounding_{uuid.uuid4().hex}"
        test_dir.mkdir(parents=True, exist_ok=False)
        try:
            config_path = test_dir / "config.ini"
            config_path.write_text(
                "\n".join(
                    [
                        "[UncertaintyRounding]",
                        "significant_digits = 2",
                        "rounding_mode = round_up  # round_up or 5_percent",
                        "",
                    ]
                ),
                encoding="utf-8",
            )

            loader = ConfigLoader(str(config_path))
            self.assertEqual(loader.config.get("UncertaintyRounding", "rounding_mode"), "round_up")

            with patch.object(config_loader, '_DEFAULT_CONFIG_PATH', config_path):
                self.assertEqual(number_formatter.format_expanded_uncertainty(288.6), "290")
        finally:
            shutil.rmtree(test_dir, ignore_errors=True)


def test_cached_config_reads_equal_size_edits_with_same_timestamp(tmp_path, monkeypatch):
    config_path = tmp_path / 'config.ini'
    monkeypatch.setattr(config_loader, '_DEFAULT_CONFIG_PATH', config_path)
    config_path.write_text('[Calculation]\nprecision = 28\n', encoding='utf-8')
    stamp = config_path.stat()
    assert ConfigLoader.read_cached().get_precision() == 28

    config_path.write_text('[Calculation]\nprecision = 42\n', encoding='utf-8')
    os.utime(config_path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert ConfigLoader.read_cached().get_precision() == 42


def test_calculation_config_is_refreshed_between_operations(tmp_path, monkeypatch):
    config_path = tmp_path / 'config.ini'
    monkeypatch.setattr(config_loader, '_DEFAULT_CONFIG_PATH', config_path)
    config_path.write_text('[Calculation]\nprecision = 28\n', encoding='utf-8')

    with use_calculation_config():
        first = ConfigLoader.read_cached()
        assert first.get_precision() == 28
        config_path.write_text('[Calculation]\nprecision = 42\n', encoding='utf-8')
        assert ConfigLoader.read_cached() is first

    with use_calculation_config():
        assert ConfigLoader.read_cached().get_precision() == 42


if __name__ == "__main__":
    unittest.main()

