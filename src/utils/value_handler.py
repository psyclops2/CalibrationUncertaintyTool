import traceback
from contextlib import contextmanager

from .app_logger import log_error
from .translation_keys import NORMAL_DISTRIBUTION
from .variable_utils import get_distribution_translation_key, evaluate_type_a_value
from decimal import DecimalException


class ValueHandler:
    def __init__(self, main_window, current_value_index=0):
        self.main_window = main_window
        self.current_value_index = current_value_index
        self._reference_check_pending = None

    @contextmanager
    def read_calibration_point(self):
        """Check references once during a synchronous read of the input values."""
        if self._reference_check_pending is not None:
            yield
            return
        self._reference_check_pending = True
        try:
            yield
        finally:
            self._reference_check_pending = None

    def _references_may_have_changed(self):
        if self._reference_check_pending is not None:
            self._reference_check_pending = True

    def _get_current_value_data(self, var):
        if self._reference_check_pending is not False and hasattr(self.main_window, 'refresh_references'):
            self.main_window.refresh_references()
            if self._reference_check_pending is not None:
                self._reference_check_pending = False
        error = getattr(self.main_window, 'reference_errors', {}).get((var,self.current_value_index))
        if error:
            raise ValueError(f"{var}: {error}")
        if var not in self.main_window.variable_values:
            return None, None
        var_data = self.main_window.variable_values.get(var)
        if not isinstance(var_data, dict):
            return None, None

        values = var_data.get("values", [])
        if not isinstance(values, list):
            return None, None
        if self.current_value_index < 0 or self.current_value_index >= len(values):
            return None, None

        value_data = values[self.current_value_index]
        if not isinstance(value_data, dict):
            return None, None
        if value_data.get('input_source'):
            from .input_sources import source_packet
            # Resolving a linked regression can also initialize model IDs.
            self._references_may_have_changed()
            packet = source_packet(self.main_window, var, self.current_value_index)
            value_data.update(central_value=str(packet['mean']), standard_uncertainty=str(packet['u']),
                              degrees_of_freedom=str(packet['df']))
        elif var_data.get('type') == 'A' and 'evaluation_mode' in value_data:
            try:
                evaluated = evaluate_type_a_value(value_data)
                if evaluated != value_data:
                    self._references_may_have_changed()
                value_data.update(evaluated)
            except (ValueError, DecimalException) as error:
                raise ValueError(f'{var}: Type A評価を確認してください: {error}') from error
        return var_data, value_data

    def get_central_value(self, var):
        """Get the central value for the current calibration point."""
        try:
            _, value_data = self._get_current_value_data(var)
            if not value_data:
                return ""
            return value_data.get("central_value", "")
        except ValueError:
            raise
        except Exception as e:
            log_error(f"中央値取得エラー: {str(e)}", details=traceback.format_exc())
            return ""

    def get_standard_uncertainty(self, var):
        """Get the standard uncertainty for the current calibration point."""
        try:
            var_data, value_data = self._get_current_value_data(var)
            if not var_data or not value_data:
                return ""

            value_type = var_data.get("type")
            if value_type == "fixed":
                return "0"

            return value_data.get("standard_uncertainty", "")
        except ValueError:
            raise
        except Exception as e:
            log_error(f"標準不確かさ取得エラー: {str(e)}", details=traceback.format_exc())
            return ""

    def get_degrees_of_freedom(self, var):
        """Get degrees of freedom for the current calibration point."""
        try:
            _, value_data = self._get_current_value_data(var)
            if not value_data:
                return ""
            return value_data.get("degrees_of_freedom", "")
        except ValueError:
            raise
        except Exception as e:
            log_error(f"自由度取得エラー: {str(e)}", details=traceback.format_exc())
            return ""

    def get_distribution(self, var):
        """Get distribution (Type A returns normal distribution; Type B returns configured distribution)."""
        try:
            var_data, _ = self._get_current_value_data(var)
            if not var_data:
                return ""
            var_type = var_data.get("type")
            if var_type == "A":
                return NORMAL_DISTRIBUTION
            if var_type != "B":
                return ""
            distribution = var_data.get("distribution", "")
            return get_distribution_translation_key(distribution) or distribution
        except ValueError:
            raise
        except Exception as e:
            log_error(f"分布取得エラー: {str(e)}", details=traceback.format_exc())
            return ""

    def update_variable_value(self, var, field, value):
        """Update a specific field of a variable's value."""
        try:
            if var not in self.main_window.variable_values:
                return False

            var_data = self.main_window.variable_values[var]

            if "values" not in var_data:
                var_data["values"] = [{}]

            while len(var_data["values"]) <= self.current_value_index:
                var_data["values"].append({})

            if self.current_value_index >= 0:
                if field == "distribution":
                    value = get_distribution_translation_key(value) or value
                var_data["values"][self.current_value_index][field] = value
                self._references_may_have_changed()
                return True

            return False

        except ValueError:
            raise
        except Exception as e:
            log_error(f"値更新エラー: {str(e)}", details=traceback.format_exc())
            return False
