import math
import traceback
from decimal import Decimal, getcontext
from .config_loader import ConfigLoader
from .app_logger import log_error
from .number_formatter import normalize_zero_decimal
from .translation_keys import (
    NORMAL_DISTRIBUTION,
    RECTANGULAR_DISTRIBUTION,
    TRIANGULAR_DISTRIBUTION,
    U_DISTRIBUTION,
)


def calculate_type_a_uncertainty(measurements_str):
    """TypeA不確かさ（測定値の平均と標準不確かさ）を計算する。"""
    try:
        if not measurements_str:
            return None, None, None, None

        # カンマ区切りの測定値文字列を Decimal に変換
        measurements = [Decimal(x.strip()) for x in measurements_str.split(",")]

        if not measurements:
            return None, None, None, None

        # 自由度 = n - 1
        degrees_of_freedom = len(measurements) - 1

        # 中央値（ここでは算術平均）
        central_value = sum(measurements) / Decimal(len(measurements))

        # 標準不確かさ = 標本標準偏差 / sqrt(n)
        if len(measurements) > 1:
            variance = sum((x - central_value) ** 2 for x in measurements) / Decimal(
                len(measurements) - 1
            )
            standard_uncertainty = variance.sqrt() / Decimal(len(measurements)).sqrt()
        else:
            standard_uncertainty = 0

        return degrees_of_freedom, normalize_zero_decimal(central_value), normalize_zero_decimal(Decimal(str(standard_uncertainty))), measurements_str

    except Exception as e:
        log_error(f"TypeA不確かさ計算エラー: {str(e)}", details=traceback.format_exc())
        return None, None, None, None


TYPE_A_MODES = {
    'sample': '観測列から評価',
    'pooled': 'プール標準偏差を使用',
    'summary': '評価済み統計量を入力',
}


def evaluate_type_a_value(value):
    """Evaluate a point's explicit Type A method without changing its source data."""
    result = dict(value)
    mode = value.get('evaluation_mode', 'sample')
    if mode not in TYPE_A_MODES:
        raise ValueError('Type Aの評価方法が不正です')
    if mode == 'summary':
        mean = Decimal(str(value.get('central_value', '')))
        uncertainty = Decimal(str(value.get('standard_uncertainty', '')))
        df = Decimal(str(value.get('degrees_of_freedom', '')))
    else:
        text = str(value.get('measurements', '')).strip()
        measurements = [Decimal(x.strip()) for x in text.split(',')]
        if not measurements or not all(x.is_finite() for x in measurements):
            raise ValueError('有限の観測値を入力してください')
        mean = sum(measurements) / Decimal(len(measurements))
        if mode == 'pooled':
            sigma = Decimal(str(value.get('pooled_standard_deviation', '')))
            if not sigma.is_finite() or sigma < 0:
                raise ValueError('プール標準偏差は有限の0以上の数値にしてください')
            uncertainty = sigma / Decimal(len(measurements)).sqrt()
            df = Decimal(str(value.get('pooled_degrees_of_freedom', '')))
        else:
            if len(measurements) < 2:
                raise ValueError('観測列からの評価には2個以上の観測値が必要です')
            df = Decimal(len(measurements)-1)
            variance = sum((x-mean)**2 for x in measurements) / df
            uncertainty = variance.sqrt() / Decimal(len(measurements)).sqrt()
    if not mean.is_finite() or not uncertainty.is_finite() or uncertainty < 0:
        raise ValueError('中心値は有限値、標準不確かさは有限の0以上の数値にしてください')
    if df.is_nan() or df <= 0:
        raise ValueError('自由度は正の数またはinfを入力してください')
    mean = normalize_zero_decimal(mean)
    uncertainty = normalize_zero_decimal(uncertainty)
    result.update(central_value=str(mean), standard_uncertainty=str(uncertainty),
                  degrees_of_freedom='inf' if df.is_infinite() else str(df))
    return result


DISTRIBUTION_DIVISOR_SYMBOLS = {
    RECTANGULAR_DISTRIBUTION: "√3",
    TRIANGULAR_DISTRIBUTION: "√6",
    U_DISTRIBUTION: "√2",
}

_SYMBOL_TO_DISTRIBUTION = {symbol: dist for dist, symbol in DISTRIBUTION_DIVISOR_SYMBOLS.items()}

_DISTRIBUTION_EXACT_DIVISORS = {
    RECTANGULAR_DISTRIBUTION: math.sqrt(3),
    TRIANGULAR_DISTRIBUTION: math.sqrt(6),
    U_DISTRIBUTION: math.sqrt(2),
}


def parse_divisor_decimal(divisor_str) -> Decimal:
    """除数文字列（数値または √3 等の記号）を Decimal に変換する。"""
    text = str(divisor_str).strip()
    if text in _SYMBOL_TO_DISTRIBUTION:
        dist_key = _SYMBOL_TO_DISTRIBUTION[text]
        numeric = get_distribution_divisor(dist_key)
        return Decimal(str(numeric))
    return Decimal(text)


def format_divisor_display(divisor, distribution=None) -> str:
    """UIやレポート表示向けに、既知分布の除数を √3 等の記号表記へ変換する。"""
    dist_key = get_distribution_translation_key(distribution)
    text = "" if divisor is None else str(divisor).strip()
    if dist_key in DISTRIBUTION_DIVISOR_SYMBOLS:
        symbol = DISTRIBUTION_DIVISOR_SYMBOLS[dist_key]
        if not text or text == symbol:
            return symbol
        try:
            numeric = float(text)
        except (TypeError, ValueError):
            return text
        expected_list = [_DISTRIBUTION_EXACT_DIVISORS[dist_key]]
        configured = get_distribution_divisor(dist_key)
        if configured:
            try:
                expected_list.append(float(configured))
            except (TypeError, ValueError):
                pass
        if any(math.isclose(numeric, expected, rel_tol=1e-4) for expected in expected_list):
            return symbol
    return text


def calculate_type_b_uncertainty(half_width_str, divisor_str):
    """TypeB不確かさ（半値幅と除数から標準不確かさ）を計算する。"""
    try:
        if not half_width_str or not divisor_str:
            return None, None

        # 精度設定を反映
        config = ConfigLoader.read_cached()
        getcontext().prec = config.get_precision()

        # 文字列を Decimal に変換
        half_width = Decimal(str(half_width_str).strip())
        divisor = parse_divisor_decimal(divisor_str)

        # 標準不確かさ = 半値幅 / 除数
        standard_uncertainty = normalize_zero_decimal(half_width / divisor)
        half_width = normalize_zero_decimal(half_width)

        return half_width, standard_uncertainty

    except ValueError:
        log_error("数値変換エラー")
        return None, None
    except Exception as e:
        log_error(f"TypeB不確かさ計算エラー: {str(e)}", details=traceback.format_exc())
        return None, None


def get_distribution_divisor(distribution):
    """分布に対応する除数を返す。"""
    config = ConfigLoader.read_cached()
    divisors = config.get_distribution_divisors()
    distribution_key = get_distribution_translation_key(distribution)
    if not distribution_key:
        distribution_key = distribution
    return {
        NORMAL_DISTRIBUTION: "",  # 正規分布
        RECTANGULAR_DISTRIBUTION: divisors["rectangular"],  # 一様（矩形）分布
        TRIANGULAR_DISTRIBUTION: divisors["triangular"],  # 三角分布
        U_DISTRIBUTION: divisors["u"],  # U字分布
        "Normal Distribution": "",
        "Rectangular Distribution": divisors["rectangular"],
        "Triangular Distribution": divisors["triangular"],
        "U-shaped Distribution": divisors["u"],
    }.get(distribution_key, "")


def get_distribution_translation_key(distribution):
    """分布名（表示名/翻訳キー）を翻訳キーに正規化して返す。"""
    distribution_map = {
        "Normal Distribution": NORMAL_DISTRIBUTION,
        "Rectangular Distribution": RECTANGULAR_DISTRIBUTION,
        "Triangular Distribution": TRIANGULAR_DISTRIBUTION,
        "U-shaped Distribution": U_DISTRIBUTION,
    }
    if distribution in distribution_map:
        return distribution_map[distribution]
    if distribution in distribution_map.values():
        return distribution
    return ""


def create_empty_value_dict():
    """空の値辞書を作成する。"""
    return {
        "measurements": "",
        "degrees_of_freedom": "",
        "central_value": "",
        "standard_uncertainty": "",
        "half_width": "",
        "description": "",
        "divisor": "",
    }


def find_variable_item(variable_list, variable_name):
    """変数リストから variable_name に一致する項目を探す。"""
    from PySide6.QtCore import Qt
    for i in range(variable_list.count()):
        item = variable_list.item(i)
        if item.data(Qt.UserRole) == variable_name:
            return item
    return None
