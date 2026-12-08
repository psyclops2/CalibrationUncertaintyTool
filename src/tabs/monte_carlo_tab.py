from src.utils.ui_translation import tr_ui
from PySide6.QtWidgets import QMessageBox
from src.utils.correlation_utils import build_correlation_matrix, validate_correlation_matrix
import traceback
import math
import copy
import secrets
from datetime import datetime, timezone

import numpy as np
import sympy as sp
from src.utils.model_functions import ModelFunctionCall
from PySide6.QtCore import Qt, QByteArray, QBuffer, QIODevice
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QApplication,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QLineEdit,
    QFileDialog,
    QSpinBox,
    QProgressDialog,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from src.tabs.base_tab import BaseTab
from src.utils.app_logger import log_error
from src.utils.equation_handler import EquationHandler
from src.utils.equation_normalizer import normalize_equation_text
from src.utils.translation_keys import *
from src.utils.value_handler import ValueHandler
from src.utils.variable_utils import get_distribution_translation_key
from src.utils.monte_carlo_validation import run_monte_carlo, gum_result, compare, input_fingerprint
from src.utils.monte_carlo_report import validation_html, comparison_document
from src.utils.config_loader import ConfigLoader


class HistogramWidget(QWidget):
    DEFAULT_BINS = 80

    def __init__(self, parent=None):
        super().__init__(parent)
        self._samples = np.array([], dtype=float)
        self._counts = np.array([], dtype=float)
        self._bins = np.array([], dtype=float)
        self._sigma_bounds = None
        self._interval95_bounds = None
        self._empirical_interval95_bounds = None
        self._normal_curve_mean = None
        self._normal_curve_std = None
        self._median_value = None
        self._legend_label_sigma = "1σ"
        self._legend_label_interval = "95%"
        self._legend_label_empirical_interval = "95% Empirical"
        self._legend_label_normal = "Normal"
        self._legend_label_median = "Median"
        self._empty_text = "No data"
        self.setMinimumHeight(260)

    def set_empty_text(self, text):
        self._empty_text = text
        self.update()

    def clear_data(self):
        self._samples = np.array([], dtype=float)
        self._counts = np.array([], dtype=float)
        self._bins = np.array([], dtype=float)
        self._sigma_bounds = None
        self._interval95_bounds = None
        self._empirical_interval95_bounds = None
        self._normal_curve_mean = None
        self._normal_curve_std = None
        self._median_value = None
        self.update()

    def set_data(self, samples):
        array = np.asarray(samples, dtype=float)
        array = array[np.isfinite(array)]
        if array.size == 0:
            self.clear_data()
            return

        self._samples = array
        counts, bins = np.histogram(array, bins=self.DEFAULT_BINS)
        self._counts = counts.astype(float)
        self._bins = bins.astype(float)
        self.update()

    def set_reference_lines(self, sigma_bounds, interval95_bounds, empirical_interval95_bounds=None):
        self._sigma_bounds = sigma_bounds
        self._interval95_bounds = interval95_bounds
        self._empirical_interval95_bounds = empirical_interval95_bounds
        self.update()

    def set_normal_curve(self, mean_value, std_value):
        if mean_value is None or std_value is None or float(std_value) <= 0:
            self._normal_curve_mean = None
            self._normal_curve_std = None
        else:
            self._normal_curve_mean = float(mean_value)
            self._normal_curve_std = float(std_value)
        self.update()

    def set_median_line(self, median_value):
        if median_value is None:
            self._median_value = None
        else:
            self._median_value = float(median_value)
        self.update()

    def set_legend_labels(
        self,
        sigma_label,
        interval_label,
        empirical_interval_label,
        normal_label,
        median_label,
    ):
        self._legend_label_sigma = sigma_label
        self._legend_label_interval = interval_label
        self._legend_label_empirical_interval = empirical_interval_label
        self._legend_label_normal = normal_label
        self._legend_label_median = median_label
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(255, 255, 255))

        margin_left = 55
        margin_right = 25
        margin_top = 20
        margin_bottom = 35

        plot_rect = self.rect().adjusted(
            margin_left,
            margin_top,
            -margin_right,
            -margin_bottom,
        )

        if plot_rect.width() <= 0 or plot_rect.height() <= 0:
            return

        if self._counts.size == 0:
            painter.setPen(QPen(QColor(100, 100, 100)))
            painter.drawText(self.rect(), Qt.AlignCenter, self._empty_text)
            return

        axis_pen = QPen(QColor(60, 60, 60))
        axis_pen.setWidth(1)
        painter.setPen(axis_pen)
        painter.drawLine(plot_rect.bottomLeft(), plot_rect.topLeft())
        painter.drawLine(plot_rect.bottomLeft(), plot_rect.bottomRight())

        max_count = float(np.max(self._counts))
        if max_count <= 0:
            painter.drawText(self.rect(), Qt.AlignCenter, self._empty_text)
            return

        bar_count = len(self._counts)
        bar_width = plot_rect.width() / max(bar_count, 1)
        painter.setPen(QPen(QColor(52, 120, 246)))
        painter.setBrush(QColor(140, 184, 255))

        for index, count in enumerate(self._counts):
            height_ratio = float(count) / max_count if max_count else 0.0
            bar_height = plot_rect.height() * height_ratio
            left = plot_rect.left() + index * bar_width + 1.0
            top = plot_rect.bottom() - bar_height
            width = max(bar_width - 2.0, 1.0)
            painter.drawRect(int(left), int(top), int(width), int(bar_height))

        x_min = float(self._bins[0])
        x_max = float(self._bins[-1])
        bin_width = float(self._bins[1] - self._bins[0]) if len(self._bins) > 1 else 1.0

        if (
            self._normal_curve_mean is not None
            and self._normal_curve_std is not None
            and self._normal_curve_std > 0
            and x_max > x_min
        ):
            xs = np.linspace(x_min, x_max, 220)
            std = self._normal_curve_std
            mean = self._normal_curve_mean
            coeff = 1.0 / (std * np.sqrt(2.0 * np.pi))
            pdf = coeff * np.exp(-0.5 * ((xs - mean) / std) ** 2)
            ys = pdf * max(len(self._samples), 1) * max(bin_width, 1e-12)

            curve_pen = QPen(QColor(255, 140, 0))
            curve_pen.setWidth(2)
            painter.setPen(curve_pen)

            prev_point = None
            for x_value, y_count in zip(xs, ys):
                x_ratio = (float(x_value) - x_min) / (x_max - x_min)
                y_ratio = float(y_count) / max_count if max_count > 0 else 0.0
                x_pos = plot_rect.left() + x_ratio * plot_rect.width()
                y_pos = plot_rect.bottom() - y_ratio * plot_rect.height()
                point = (int(x_pos), int(y_pos))
                if prev_point is not None:
                    painter.drawLine(prev_point[0], prev_point[1], point[0], point[1])
                prev_point = point

        def draw_vertical(value, pen):
            if x_max <= x_min:
                return
            ratio = (float(value) - x_min) / (x_max - x_min)
            x_pos = plot_rect.left() + ratio * plot_rect.width()
            if x_pos < plot_rect.left() or x_pos > plot_rect.right():
                return
            painter.setPen(pen)
            painter.drawLine(int(x_pos), plot_rect.top(), int(x_pos), plot_rect.bottom())

        if self._sigma_bounds is not None:
            sigma_pen = QPen(QColor(34, 139, 34))
            sigma_pen.setWidth(2)
            sigma_pen.setStyle(Qt.DashLine)
            draw_vertical(self._sigma_bounds[0], sigma_pen)
            draw_vertical(self._sigma_bounds[1], sigma_pen)

        if self._interval95_bounds is not None:
            interval_pen = QPen(QColor(220, 20, 60))
            interval_pen.setWidth(2)
            interval_pen.setStyle(Qt.DashDotLine)
            draw_vertical(self._interval95_bounds[0], interval_pen)
            draw_vertical(self._interval95_bounds[1], interval_pen)

        if self._empirical_interval95_bounds is not None:
            empirical_pen = QPen(QColor(0, 139, 139))
            empirical_pen.setWidth(2)
            empirical_pen.setStyle(Qt.DotLine)
            draw_vertical(self._empirical_interval95_bounds[0], empirical_pen)
            draw_vertical(self._empirical_interval95_bounds[1], empirical_pen)

        if self._median_value is not None:
            median_pen = QPen(QColor(148, 0, 211))
            median_pen.setWidth(2)
            draw_vertical(self._median_value, median_pen)

        legend_y = plot_rect.top() + 12
        legend_x = plot_rect.right() - 210
        sigma_pen_legend = QPen(QColor(34, 139, 34))
        sigma_pen_legend.setWidth(2)
        sigma_pen_legend.setStyle(Qt.DashLine)
        painter.setPen(sigma_pen_legend)
        painter.drawLine(legend_x, legend_y, legend_x + 18, legend_y)
        painter.setPen(QPen(QColor(40, 40, 40)))
        painter.drawText(legend_x + 24, legend_y + 4, self._legend_label_sigma)

        interval_pen_legend = QPen(QColor(220, 20, 60))
        interval_pen_legend.setWidth(2)
        interval_pen_legend.setStyle(Qt.DashDotLine)
        painter.setPen(interval_pen_legend)
        painter.drawLine(legend_x, legend_y + 16, legend_x + 18, legend_y + 16)
        painter.setPen(QPen(QColor(40, 40, 40)))
        painter.drawText(legend_x + 24, legend_y + 20, self._legend_label_interval)

        empirical_pen_legend = QPen(QColor(0, 139, 139))
        empirical_pen_legend.setWidth(2)
        empirical_pen_legend.setStyle(Qt.DotLine)
        painter.setPen(empirical_pen_legend)
        painter.drawLine(legend_x, legend_y + 32, legend_x + 18, legend_y + 32)
        painter.setPen(QPen(QColor(40, 40, 40)))
        painter.drawText(legend_x + 24, legend_y + 36, self._legend_label_empirical_interval)

        normal_pen_legend = QPen(QColor(255, 140, 0))
        normal_pen_legend.setWidth(2)
        painter.setPen(normal_pen_legend)
        painter.drawLine(legend_x, legend_y + 48, legend_x + 18, legend_y + 48)
        painter.setPen(QPen(QColor(40, 40, 40)))
        painter.drawText(legend_x + 24, legend_y + 52, self._legend_label_normal)

        median_pen_legend = QPen(QColor(148, 0, 211))
        median_pen_legend.setWidth(2)
        painter.setPen(median_pen_legend)
        painter.drawLine(legend_x, legend_y + 64, legend_x + 18, legend_y + 64)
        painter.setPen(QPen(QColor(40, 40, 40)))
        painter.drawText(legend_x + 24, legend_y + 68, self._legend_label_median)

        painter.setPen(QPen(QColor(80, 80, 80)))
        min_text = f"{self._bins[0]:.6g}"
        max_text = f"{self._bins[-1]:.6g}"
        painter.drawText(
            plot_rect.left() - 2,
            self.height() - 8,
            min_text,
        )
        max_text_width = painter.fontMetrics().horizontalAdvance(max_text)
        painter.drawText(
            plot_rect.right() - max_text_width + 2,
            self.height() - 8,
            max_text,
        )
        y_text = f"{int(max_count)}"
        painter.drawText(8, plot_rect.top() + 5, y_text)


class MonteCarloTab(BaseTab):
    DEFAULT_SAMPLE_COUNT = 2000000
    _SQRT2 = math.sqrt(2.0)
    _EPSILON = 1e-12

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent = parent
        self.value_handler = ValueHandler(parent)
        self.equation_handler = EquationHandler(parent)
        self._has_simulation_result = False
        self._last_simulation_key = None
        self._comparison_records = {}
        self._running = False
        self._rng = np.random
        self.setup_ui()
        self.refresh_controls()

    def setup_ui(self):
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)

        self.settings_group = QGroupBox()
        settings_layout = QFormLayout()

        self.value_combo = QComboBox()
        self.value_combo.currentIndexChanged.connect(self.on_selection_changed)
        self.value_label = QLabel()
        settings_layout.addRow(self.value_label, self.value_combo)

        self.variable_combo = QComboBox()
        self.variable_combo.currentIndexChanged.connect(self.on_selection_changed)
        self.variable_label = QLabel()
        settings_layout.addRow(self.variable_label, self.variable_combo)

        self.samples_spin = QSpinBox()
        self.samples_spin.setRange(100, 10000000)
        self.samples_spin.setValue(self.DEFAULT_SAMPLE_COUNT)
        self.samples_spin.setSingleStep(1000)
        self.samples_spin.valueChanged.connect(self.on_selection_changed)
        self.samples_label = QLabel()
        settings_layout.addRow(self.samples_label, self.samples_spin)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem('', 'adaptive')
        self.mode_combo.addItem('', 'fixed')
        self.mode_label = QLabel()
        settings_layout.addRow(self.mode_label, self.mode_combo)
        self.probability_combo = QComboBox()
        self.probability_combo.setEditable(True)
        self.probability_combo.addItems(['95', '95.45', '99'])
        self.probability_label = QLabel()
        settings_layout.addRow(self.probability_label, self.probability_combo)
        self.interval_combo = QComboBox()
        self.interval_combo.addItem('', 'equal_tail')
        self.interval_combo.addItem('', 'shortest')
        self.interval_label = QLabel()
        settings_layout.addRow(self.interval_label, self.interval_combo)
        self.tolerance_combo = QComboBox()
        self.tolerance_combo.addItem('', 1)
        self.tolerance_combo.addItem('', 2)
        self.tolerance_combo.addItem('', 'manual')
        self.tolerance_combo.setCurrentIndex(1)
        self.tolerance_label = QLabel()
        settings_layout.addRow(self.tolerance_label, self.tolerance_combo)
        self.tolerance_edit = QLineEdit()
        self.tolerance_edit.setEnabled(False)
        self.tolerance_value_label = QLabel()
        settings_layout.addRow(self.tolerance_value_label, self.tolerance_edit)
        self.mode_combo.currentIndexChanged.connect(self.on_selection_changed)
        self.probability_combo.currentTextChanged.connect(self.on_selection_changed)
        self.interval_combo.currentIndexChanged.connect(self.on_selection_changed)
        self.tolerance_combo.currentIndexChanged.connect(self.on_selection_changed)
        self.tolerance_combo.currentIndexChanged.connect(
            lambda: self.tolerance_edit.setEnabled(self.tolerance_combo.currentData() == 'manual'))
        self.tolerance_edit.textChanged.connect(self.on_selection_changed)

        self.run_button = QPushButton()
        self.run_button.clicked.connect(self.run_simulation)
        self.save_trial_button = QPushButton(tr_ui('比較結果を保存…'))
        self.save_trial_button.setEnabled(False)
        self.save_trial_button.clicked.connect(self.save_trial)
        run_layout = QHBoxLayout()
        run_layout.addWidget(self.run_button)
        run_layout.addWidget(self.save_trial_button)
        run_layout.addStretch(1)
        settings_layout.addRow(run_layout)
        self.seed_edit = QLineEdit()
        self.seed_edit.setPlaceholderText(tr_ui('空欄は自動。再現する場合は保存した乱数シードを指定'))
        self.seed_edit.textChanged.connect(self.on_selection_changed)
        self.seed_label = QLabel(tr_ui('乱数シード'))
        settings_layout.addRow(self.seed_label,self.seed_edit)
        settings_layout.setRowVisible(self.seed_edit,False)
        advanced = QPushButton(tr_ui('詳細な試行条件'))
        self.advanced_button = advanced
        advanced.setCheckable(True)
        advanced.toggled.connect(lambda checked:settings_layout.setRowVisible(self.seed_edit,checked))
        settings_layout.addRow(advanced)

        self.settings_group.setLayout(settings_layout)
        layout.addWidget(self.settings_group)

        self.plot_group = QGroupBox()
        plot_layout = QVBoxLayout()
        self.histogram_widget = HistogramWidget(self)
        plot_layout.addWidget(self.histogram_widget)
        self.plot_group.setLayout(plot_layout)
        layout.addWidget(self.plot_group)

        self.stats_group = QGroupBox()
        stats_layout = QFormLayout()
        self.mean_text = QLabel("--")
        self.std_text = QLabel("--")
        self.interval95_text = QLabel("--")
        self.interval95_empirical_text = QLabel("--")
        self.min_text = QLabel("--")
        self.max_text = QLabel("--")
        self.trial_note = QLabel('')
        self.trial_note.setWordWrap(True)
        self.mean_label = QLabel()
        self.std_label = QLabel()
        self.interval95_label = QLabel()
        self.interval95_empirical_label = QLabel()
        self.min_label = QLabel()
        self.max_label = QLabel()
        stats_layout.addRow(self.mean_label, self.mean_text)
        stats_layout.addRow(self.std_label, self.std_text)
        stats_layout.addRow(self.interval95_label, self.interval95_text)
        stats_layout.addRow(self.interval95_empirical_label, self.interval95_empirical_text)
        stats_layout.addRow(self.min_label, self.min_text)
        stats_layout.addRow(self.max_label, self.max_text)
        stats_layout.addRow(self.trial_note)
        self.stats_group.setLayout(stats_layout)
        layout.addWidget(self.stats_group)
        self.comparison_display = QTextBrowser()
        self.comparison_display.setMinimumHeight(470)
        self.comparison_display.hide()
        layout.insertWidget(1, self.comparison_display)

        self.retranslate_ui()

    def retranslate_ui(self):
        for widget, source in (
            (self.mode_label, tr_ui('試行方法')),
            (self.probability_label, tr_ui('包含確率（%）')),
            (self.interval_label, tr_ui('検証に使う区間')),
            (self.tolerance_label, tr_ui('比較許容差の設定')),
            (self.tolerance_value_label, tr_ui('直接指定の許容差 δ')),
        ):
            widget.setText(source)
        for combo, labels in (
            (self.mode_combo, [tr_ui('適応計算（JCGM 101）'), tr_ui('固定試行数（分布の確認）')]),
            (self.interval_combo, [tr_ui('両側等確率区間'), tr_ui('最短包含区間')]),
            (self.tolerance_combo, [tr_ui('自動：uの有効数字1桁'), tr_ui('自動：uの有効数字2桁'), tr_ui('数値を直接指定')]),
        ):
            combo.blockSignals(True)
            for index, label in enumerate(labels):
                combo.setItemText(index, label)
            combo.blockSignals(False)
        self.tolerance_edit.setPlaceholderText(tr_ui('正の数値・出力量と同じ単位（例：0.005）'))
        self.save_trial_button.setText(tr_ui('比較結果を保存…'))
        self.seed_label.setText(tr_ui('乱数シード'))
        self.advanced_button.setText(tr_ui('詳細な試行条件'))
        self.seed_edit.setPlaceholderText(tr_ui('空欄は自動。再現する場合は保存した乱数シードを指定'))
        self.settings_group.setTitle(self.tr(MONTE_CARLO_SETTINGS))
        self.plot_group.setTitle(self.tr(MONTE_CARLO_PLOT))
        self.stats_group.setTitle(self.tr(MONTE_CARLO_STATS))
        self.value_label.setText(self.tr(CALIBRATION_POINT) + ":")
        self.variable_label.setText(self.tr(RESULT_VARIABLE) + ":")
        self.samples_label.setText(tr_ui('試行数（適応計算では上限）') + ':')
        self.run_button.setText(self.tr(MONTE_CARLO_RUN))
        self.mean_label.setText(self.tr(MONTE_CARLO_MEAN) + ":")
        self.std_label.setText(self.tr(MONTE_CARLO_STD) + ":")
        self.interval95_label.setText(tr_ui('GUMの比較区間') + ':')
        self.interval95_empirical_label.setText(tr_ui('MCの包含区間') + ':')
        self.min_label.setText(self.tr(MONTE_CARLO_MIN) + ":")
        self.max_label.setText(self.tr(MONTE_CARLO_MAX) + ":")
        self.histogram_widget.set_empty_text(self.tr(MONTE_CARLO_NO_DATA))
        self.histogram_widget.set_legend_labels(
            "1σ",
            tr_ui('GUMの比較区間'),
            tr_ui('MCの包含区間'),
            self.tr(MONTE_CARLO_NORMAL_CURVE),
            self.tr(MONTE_CARLO_MEDIAN),
        )
        self.refresh_controls()
        if getattr(self, '_trial_record', None):
            self._display_trial()

    def showEvent(self, event):
        self.refresh_controls()
        super().showEvent(event)

    def refresh_controls(self):
        previous_key = self._current_selection_key()
        self.update_value_combo()
        self.update_variable_combo()
        current_key = self._current_selection_key()
        if current_key is None:
            self._invalidate_results(clear_display=True)
            return
        if self._has_simulation_result and previous_key != current_key:
            self._invalidate_results(clear_display=True)
        record = getattr(self, '_trial_record', None)
        if record is not None and self.comparison_record(*current_key[:2]) is None:
            self._invalidate_results(clear_display=True)

    def update_value_combo(self):
        current_text = self.value_combo.currentText()
        self.value_combo.blockSignals(True)
        self.value_combo.clear()
        for name in getattr(self.parent, "value_names", []):
            self.value_combo.addItem(name)
        if current_text:
            index = self.value_combo.findText(current_text)
            if index >= 0:
                self.value_combo.setCurrentIndex(index)
        if self.value_combo.currentIndex() < 0 and self.value_combo.count() > 0:
            self.value_combo.setCurrentIndex(0)
        self.value_combo.blockSignals(False)

    def update_variable_combo(self):
        current_text = self.variable_combo.currentText()
        self.variable_combo.blockSignals(True)
        self.variable_combo.clear()

        variables = list(getattr(self.parent, "result_variables", []))
        for variable in variables:
            self.variable_combo.addItem(variable)

        if current_text:
            index = self.variable_combo.findText(current_text)
            if index >= 0:
                self.variable_combo.setCurrentIndex(index)
        if self.variable_combo.currentIndex() < 0 and self.variable_combo.count() > 0:
            self.variable_combo.setCurrentIndex(0)
        self.variable_combo.blockSignals(False)

    def on_selection_changed(self, *_):
        if self.sender() not in (self.value_combo, self.variable_combo):
            self._comparison_records.pop((self.variable_combo.currentText(), self.value_combo.currentIndex()), None)
        self._invalidate_results(clear_display=True)

    def _current_selection_key(self):
        result_variable = self.variable_combo.currentText().strip()
        value_index = self.value_combo.currentIndex()
        if not result_variable or value_index < 0:
            return None
        sample_count = int(self.samples_spin.value())
        return (result_variable, value_index, sample_count)

    def _invalidate_results(self, clear_display=True):
        self._has_simulation_result = False
        self._last_simulation_key = None
        self._trial_record = None
        if hasattr(self,'save_trial_button'):self.save_trial_button.setEnabled(False)
        if hasattr(self,'trial_note'):self.trial_note.clear()
        if clear_display:
            self._clear_result()

    def _clear_result(self):
        self.mean_text.setText("--")
        self.std_text.setText("--")
        self.interval95_text.setText("--")
        self.interval95_empirical_text.setText("--")
        self.min_text.setText("--")
        self.max_text.setText("--")
        self.histogram_widget.set_normal_curve(None, None)
        self.histogram_widget.set_median_line(None)
        self.histogram_widget.clear_data()
        if hasattr(self, 'comparison_display'):
            self.comparison_display.clear()
            self.comparison_display.hide()

    @staticmethod
    def _format_number(value):
        return f"{value:.6g}"

    def _resolve_distribution_key(self, variable):
        distribution = self.value_handler.get_distribution(variable)
        distribution_key = get_distribution_translation_key(distribution) or distribution
        if distribution_key:
            return distribution_key

        var_info = getattr(self.parent, "variable_values", {}).get(variable, {})
        if isinstance(var_info, dict):
            saved_distribution = var_info.get("distribution", "")
            normalized = get_distribution_translation_key(saved_distribution) or saved_distribution
            if normalized:
                return normalized
        return NORMAL_DISTRIBUTION

    def _generate_samples(self, central, standard_uncertainty, distribution_key, sample_count):
        if sample_count <= 0:
            return np.array([], dtype=float)

        if standard_uncertainty == 0:
            return np.full(sample_count, central, dtype=float)

        key = get_distribution_translation_key(distribution_key) or distribution_key

        if key == RECTANGULAR_DISTRIBUTION:
            half_width = standard_uncertainty * np.sqrt(3.0)
            return self._rng.uniform(central - half_width, central + half_width, sample_count)

        if key == TRIANGULAR_DISTRIBUTION:
            half_width = standard_uncertainty * np.sqrt(6.0)
            return self._rng.triangular(
                central - half_width,
                central,
                central + half_width,
                sample_count,
            )

        if key == U_DISTRIBUTION:
            half_width = standard_uncertainty * np.sqrt(2.0)
            beta_values = self._rng.beta(0.5, 0.5, sample_count)
            return central + (2.0 * beta_values - 1.0) * half_width

        return self._rng.normal(central, standard_uncertainty, sample_count)

    def _read_correlation_value(self, matrix, var_i, var_j):
        if not isinstance(matrix, dict):
            return 0.0
        try:
            row = matrix.get(var_i, {})
            if isinstance(row, dict) and var_j in row:
                return float(row.get(var_j, 0.0))
            reverse_row = matrix.get(var_j, {})
            if isinstance(reverse_row, dict):
                return float(reverse_row.get(var_i, 0.0))
        except (TypeError, ValueError):
            return 0.0
        return 0.0

    def _build_correlation_matrix(self, variables):
        from src.utils.input_sources import statistical_state
        covariance, _, _ = statistical_state(self.parent,variables,self.value_handler.current_value_index,self.value_handler)
        sd=np.sqrt(np.maximum(0,np.diag(covariance)))
        denom=np.outer(sd,sd)
        matrix=np.divide(covariance,denom,out=np.zeros_like(covariance),where=denom!=0)
        matrix=np.clip(matrix,-1.,1.)
        np.fill_diagonal(matrix,1.)
        return matrix

    def _generate_correlated_normal_scores(self, correlation_matrix, sample_count):
        matrix = validate_correlation_matrix(correlation_matrix)
        if np.array_equal(matrix, np.eye(len(matrix))):
            return self._rng.normal(size=(sample_count, len(matrix)))
        eigenvalues, eigenvectors = np.linalg.eigh(matrix)
        transform = eigenvectors @ np.diag(np.sqrt(np.maximum(eigenvalues, 0)))
        independent = self._rng.normal(size=(sample_count, len(matrix)))
        return independent @ transform.T

    @staticmethod
    def _standard_normal_cdf(values):
        scores = np.asarray(values, dtype=float)
        scaled = scores.reshape(-1) / MonteCarloTab._SQRT2
        # Bound the temporary Python floats, including at the maximum trial count.
        block_size = 65536
        for start in range(0, scaled.size, block_size):
            block = scaled[start:start + block_size]
            block[:] = np.fromiter(map(math.erf, block.tolist()), dtype=float, count=block.size)
        scaled += 1.0
        scaled *= 0.5
        return scaled.reshape(scores.shape)

    def _transform_from_normal_scores(
        self,
        normal_scores,
        central,
        standard_uncertainty,
        distribution_key,
    ):
        if standard_uncertainty == 0:
            return np.full(normal_scores.shape[0], central, dtype=float)

        key = get_distribution_translation_key(distribution_key) or distribution_key
        if key not in (RECTANGULAR_DISTRIBUTION, TRIANGULAR_DISTRIBUTION, U_DISTRIBUTION):
            return central + standard_uncertainty * normal_scores

        probabilities = np.clip(self._standard_normal_cdf(normal_scores), self._EPSILON, 1.0 - self._EPSILON)

        if key == RECTANGULAR_DISTRIBUTION:
            half_width = standard_uncertainty * np.sqrt(3.0)
            return central + (2.0 * probabilities - 1.0) * half_width

        if key == TRIANGULAR_DISTRIBUTION:
            half_width = standard_uncertainty * np.sqrt(6.0)
            triangular = np.where(
                probabilities < 0.5,
                np.sqrt(2.0 * probabilities) - 1.0,
                1.0 - np.sqrt(2.0 * (1.0 - probabilities)),
            )
            return central + triangular * half_width

        half_width = standard_uncertainty * np.sqrt(2.0)
        return central + half_width * np.sin(np.pi * (probabilities - 0.5))

    def _sample_input_variable(self, variable, sample_count):
        central_raw = self.value_handler.get_central_value(variable)
        uncertainty_raw = self.value_handler.get_standard_uncertainty(variable)

        if central_raw in ("", None):
            raise ValueError(f"Missing central value: {variable}")

        try:
            central = float(central_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid central value: {variable}") from exc

        if uncertainty_raw in ("", None):
            standard_uncertainty = 0.0
        else:
            try:
                standard_uncertainty = float(uncertainty_raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid uncertainty: {variable}") from exc

        if standard_uncertainty < 0:
            raise ValueError(self.tr(MONTE_CARLO_INVALID_INPUT))

        distribution_key = self._resolve_distribution_key(variable)
        return self._generate_samples(
            central=central,
            standard_uncertainty=standard_uncertainty,
            distribution_key=distribution_key,
            sample_count=sample_count,
        )

    def _sample_input_variables(self, variables, sample_count):
        if not variables:
            return []

        if len(variables) == 1:
            return [self._sample_input_variable(variables[0], sample_count)]

        sampled_info = []
        for variable in variables:
            central_raw = self.value_handler.get_central_value(variable)
            uncertainty_raw = self.value_handler.get_standard_uncertainty(variable)

            if central_raw in ("", None):
                raise ValueError(f"Missing central value: {variable}")
            try:
                central = float(central_raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid central value: {variable}") from exc

            if uncertainty_raw in ("", None):
                standard_uncertainty = 0.0
            else:
                try:
                    standard_uncertainty = float(uncertainty_raw)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"Invalid uncertainty: {variable}") from exc
            if standard_uncertainty < 0:
                raise ValueError(self.tr(MONTE_CARLO_INVALID_INPUT))

            sampled_info.append(
                (
                    central,
                    standard_uncertainty,
                    self._resolve_distribution_key(variable),
                )
            )

        correlation_matrix = self._build_correlation_matrix(variables)
        normal_scores = self._generate_correlated_normal_scores(correlation_matrix, sample_count)

        sampled_values = []
        for index, (central, standard_uncertainty, distribution_key) in enumerate(sampled_info):
            sampled_values.append(
                self._transform_from_normal_scores(
                    normal_scores[:, index],
                    central=central,
                    standard_uncertainty=standard_uncertainty,
                    distribution_key=distribution_key,
                )
            )
        return sampled_values

    def _evaluate_result_samples(self, result_variable, sample_count):
        equation = self.equation_handler.get_target_equation(result_variable)
        if not equation or "=" not in equation:
            raise ValueError(f"No equation: {result_variable}")

        _, right_side = equation.split("=", 1)
        right_side = right_side.strip()
        variables = self.equation_handler.get_variables_from_equation(right_side)
        if not variables:
            raise ValueError(f"No input variables: {result_variable}")

        expression = normalize_equation_text(right_side).replace("^", "**")
        symbols, sympy_expr = self.equation_handler.parse_rhs(expression, variables, result_variable)
        ordered_symbols = [symbols[var] for var in variables]

        sampled_values = self._sample_input_variables(variables, sample_count)
        evaluator = sp.lambdify(ordered_symbols, sympy_expr, modules="numpy", dummify=True)
        result = evaluator(*sampled_values)

        if np.iscomplexobj(result):
            raise ValueError(tr_ui('モデルの計算結果が複素数です。入力範囲と式を確認してください。'))
        result_array = np.asarray(result, dtype=float)
        if result_array.ndim == 0:
            result_array = np.full(sample_count, float(result_array), dtype=float)
        if sympy_expr.has(ModelFunctionCall) and not np.isfinite(result_array).all():
            raise ValueError(tr_ui('モデル関数の有効範囲外の試行があります。'))
        return result_array.reshape(-1)

    def run_simulation(self):
        if self._running:
            return
        progress = None
        try:
            result_variable = self.variable_combo.currentText().strip()
            value_index = self.value_combo.currentIndex()
            if not result_variable or value_index < 0:
                self._invalidate_results(clear_display=True)
                return

            self.value_handler.current_value_index = value_index
            sample_count = int(self.samples_spin.value())
            try:
                probability = float(self.probability_combo.currentText().strip().rstrip('%')) / 100
            except ValueError:
                raise ValueError(tr_ui('包含確率は0%より大きく100%未満にしてください')) from None
            if not math.isfinite(probability) or not 0 < probability < 1:
                raise ValueError(tr_ui('包含確率は0%より大きく100%未満にしてください'))
            interval = self.interval_combo.currentData()
            tolerance_setting = self.tolerance_combo.currentData()
            try:
                tolerance = float(self.tolerance_edit.text()) if tolerance_setting == 'manual' else None
            except ValueError:
                raise ValueError(tr_ui('数値許容差は正の有限の数値を指定してください。')) from None
            if tolerance is not None and (not math.isfinite(tolerance) or tolerance <= 0):
                raise ValueError(tr_ui('数値許容差は正の有限の数値を指定してください。'))
            seed = int(self.seed_edit.text()) if self.seed_edit.text().strip() else secrets.randbits(32)
            if not 0<=seed<2**32:raise ValueError('乱数シードは0以上2^32未満の整数にしてください')
            if hasattr(self.parent, 'refresh_references'):
                self.parent.refresh_references()
            project = copy.deepcopy(self.parent.get_save_data())
            gum = gum_result(project, result_variable, value_index, probability)
            sampling_consistent = self._sampling_matches_gum_covariance(result_variable)
            self._invalidate_results()
            self._running = True
            progress = QProgressDialog(tr_ui('モンテカルロ計算中'), tr_ui('中断'), 0, sample_count, self)
            progress.setWindowTitle(tr_ui('GUM / モンテカルロ比較'))
            progress.setWindowModality(Qt.ApplicationModal)
            progress.setMinimumDuration(0)
            progress.setAutoClose(False)
            progress.setAutoReset(False)

            def report_progress(count, limit):
                progress.setValue(count)
                progress.setLabelText(tr_ui('試行数 {0} / 上限 {1}').format(count, limit))
                QApplication.processEvents()
                return not progress.wasCanceled()

            previous_rng = self._rng
            try:
                self._rng = np.random.RandomState(seed)
                simulation = run_monte_carlo(
                    lambda count: self._evaluate_result_samples(result_variable, count),
                    probability=probability, interval=interval, max_trials=sample_count,
                    adaptive=self.mode_combo.currentData() == 'adaptive',
                    digits=1 if tolerance_setting == 'manual' else tolerance_setting,
                    tolerance=tolerance, progress=report_progress)
            finally:
                self._rng = previous_rng
            finite_samples = simulation.pop('samples')
            summary = simulation['summary']
            self._has_simulation_result = True
            self._last_simulation_key = (result_variable, value_index, sample_count)
            self._trial_record = dict(kind='monte_carlo_trial',version=2,
                created_utc=datetime.now(timezone.utc).isoformat(),result=result_variable,
                point=self.parent.value_names[value_index],samples_requested=sample_count,
                point_index=value_index, finite_samples=simulation['finite_samples'],
                seed=seed,numpy_version=np.__version__, probability=probability,
                tolerance_mode='manual' if tolerance_setting == 'manual' else 'auto',
                digits=None if tolerance_setting == 'manual' else tolerance_setting,
                mode=self.mode_combo.currentData(), unit=project['variable_values'][result_variable].get('unit', ''),
                sampling_assumption='Linked statistical estimates use a multivariate normal approximation; other inputs use configured marginals and Gaussian copula.',
                mean=None if summary is None else summary['mean'],
                standard_uncertainty=None if summary is None else summary['u'], first_order_u=gum['u'],
                simulation=simulation, gum=gum,
                sampling_matches_gum_covariance=sampling_consistent,
                comparison=compare(gum, simulation, interval, sampling_consistent),
                input_fingerprint=input_fingerprint(project), project=project)
            self._trial_record['calculation_precision'] = ConfigLoader().get_precision()
            if probability == .95 and summary is not None:
                self._trial_record['equal_tail_95_interval'] = summary['intervals']['equal_tail']
            self._comparison_records[result_variable, value_index] = self._trial_record
            if summary is not None:
                self.histogram_widget.set_data(finite_samples)
                self.histogram_widget.set_normal_curve(summary['mean'], summary['u'])
                self.histogram_widget.set_median_line(float(np.median(finite_samples)))
            self._display_trial()
            if hasattr(self.parent,'calculation_input_signature'):
                self.parent._calculation_input_signature=self.parent.calculation_input_signature()
            self.save_trial_button.setEnabled(True)

        except Exception as e:
            self._invalidate_results(clear_display=True)
            QMessageBox.warning(self, "計算できません", str(e))
            log_error(
                f"Monte Carlo simulation error: {str(e)}",
                details=traceback.format_exc(),
            )
        finally:
            if progress is not None:
                progress.close()
                progress.deleteLater()
            self._running = False

    def _sampling_matches_gum_covariance(self, result_variable):
        """A Gaussian copula parameter is not Pearson correlation after a nonlinear marginal transform."""
        equation = self.equation_handler.get_target_equation(result_variable)
        variables = self.equation_handler.get_variables_from_equation(equation.split('=', 1)[1])
        variables = [name for name in variables if float(self.value_handler.get_standard_uncertainty(name) or 0) > 0]
        if len(variables) < 2:
            return True
        matrix = self._build_correlation_matrix(variables)
        nonnormal = [self._resolve_distribution_key(name) in (
            RECTANGULAR_DISTRIBUTION, TRIANGULAR_DISTRIBUTION, U_DISTRIBUTION) for name in variables]
        for i in range(len(variables)):
            for j in range(i):
                if matrix[i, j] != 0 and (nonnormal[i] or nonnormal[j]):
                    return False
        return True

    def _display_trial(self):
        record = self._trial_record
        summary = record['simulation']['summary']
        self.comparison_display.setHtml(validation_html(record))
        self.comparison_display.show()
        self.interval95_label.setText(tr_ui('GUMの比較区間') + ':')
        selected = record['comparison']['interval']
        label = tr_ui('両側等確率区間') if selected == 'equal_tail' else tr_ui('最短包含区間')
        self.interval95_empirical_label.setText(f"MC {record['probability'] * 100:g}% {label}:")
        self.histogram_widget.set_legend_labels(
            '1σ', tr_ui('GUMの比較区間'), label,
            self.tr(MONTE_CARLO_NORMAL_CURVE), self.tr(MONTE_CARLO_MEDIAN))
        def bounds_text(bounds):
            return '--' if bounds is None else '[' + ', '.join(self._format_number(x) for x in bounds) + ']'
        self.interval95_text.setText(bounds_text(record['gum']['interval']))
        if summary is not None:
            self.mean_text.setText(self._format_number(summary['mean']))
            self.std_text.setText(self._format_number(summary['u']))
            self.min_text.setText(self._format_number(summary['minimum']))
            self.max_text.setText(self._format_number(summary['maximum']))
            self.interval95_empirical_text.setText(bounds_text(summary['intervals'][selected]))
            self.histogram_widget.set_reference_lines(
                (summary['mean'] - summary['u'], summary['mean'] + summary['u']),
                record['gum']['interval'], summary['intervals'][selected])

    def comparison_record(self, result, point):
        """Only attach a trial to the exact model and point it was run for."""
        record = self._comparison_records.get((result, point))
        if (record is not None and record['input_fingerprint'] == input_fingerprint(self.parent.get_save_data())
                and record['calculation_precision'] == ConfigLoader().get_precision()):
            return record
        return None

    def save_trial(self):
        if not getattr(self,'_trial_record',None):return
        path,_=QFileDialog.getSaveFileName(self,tr_ui('MCの比較結果を保存'),'','HTML (*.html)')
        if not path:return
        try:
            if not path.lower().endswith(('.html', '.htm')):
                path += '.html'
            image_data = QByteArray()
            buffer = QBuffer(image_data)
            buffer.open(QIODevice.WriteOnly)
            if not self.histogram_widget.grab().save(buffer, 'PNG'):
                raise ValueError(tr_ui('グラフを保存できません。'))
            buffer.close()
            markup = comparison_document(self._trial_record, bytes(image_data.toBase64()).decode('ascii'))
            from pathlib import Path
            Path(path).write_text(markup, encoding='utf-8')
        except Exception as error:QMessageBox.warning(self,tr_ui('保存できません'),str(error))
