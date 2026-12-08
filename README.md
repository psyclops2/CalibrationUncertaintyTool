# Calibration Uncertainty Tool

## Overview
Calibration Uncertainty Tool is a desktop GUI application for uncertainty evaluation based on GUM (JCGM 100).

It supports model-equation based uncertainty budgets, multiple calibration points, correlation handling, regression support, Monte Carlo simulation, and HTML report export.

## Current Features (from code)
- Model equation input (single or multiple equations separated by commas)
- Automatic detection of input/result variables from equations
- Variable order management by drag-and-drop
- Variable settings per calibration point:
  - Type A uncertainty (measurement list -> mean, standard uncertainty, degrees of freedom)
  - Type B uncertainty (distribution, divisor, half-width, formula and input bindings)
  - Fixed values
- Calibration point management (add/remove/rename/reorder)
- External CSV and JSON tables mapped to input variables at each calibration point
- Batch input dialog for B-type and fixed-value rows across all calibration points
- Correlation matrix editing for input variables
- Uncertainty budget calculation per selected result variable and calibration point:
  - Sensitivity coefficients
  - Contribution uncertainty and contribution rates
  - Effective degrees of freedom
  - Coverage factor and expanded uncertainty
- Monte Carlo tab:
  - Sampling from normal/rectangular/triangular/U-shaped distributions
  - Histogram, normal-curve overlay, median line, equal-tail and shortest coverage intervals
  - Select 95%, 95.45%, 99%, or a custom coverage probability
  - Adaptive batches and GUM endpoint validation based on JCGM 101:2008 sections 7.7, 7.9 and 8, with separate comparison tolerance δ and MC stability tolerance δ/5
  - Explicit pending status for trial limits, cancellation, non-finite results and fixed-count runs
  - Correlated non-normal inputs remain pending because the existing Gaussian-copula sampler does not guarantee the specified Pearson correlations after marginal transforms; unavailable effective df also prevents validation
  - Comparison-specific GUM intervals use the selected probability and each point's effective df, preserving the ordinary report coverage policy
  - Comparisons stay on the MC screen and can be saved separately as self-contained HTML with the current comparison and plot; ordinary reports and project JSON do not include MC results or trial history
- Regression tab:
  - Multiple model management
  - x/u(x)/y data table
  - CSV text import (`x, u(x), y` or `x, y`)
  - Linear regression metrics and inverse estimation (`y0 -> x0, u(x0)`)
- Partial derivative tab (symbolic derivatives from equation)
- Unit validation tab (SI prefixes, g, L/mL, min, dB, and equation dimensional consistency; numerical values are not converted)
- Document info tab (document metadata, Markdown description, CSV-based revision history)
- Report tab:
  - Budget + calculation summary for all calibration points
  - HTML export
  - CSS customization via `css/default.css` + `css/custom.css`
  - Calibration certificate HTML with fixed document structure and configurable result tables
  - Certificate information and table settings saved in CUTP; generated HTML remains separate
  - Certificate styling via `css/certificate.css` and optional `css/certificate_custom.css`, embedded on export
- Japanese/English UI switching and system-locale option
- JSON save/load of project data
- Startup splash screen and file-aware window title

## Batch Input Dialog Behavior
The batch input dialog (Tools -> Bulk Input) applies values across calibration points for non-result variables.

- Target rows:
  - Type B variables: `central_value`, `half_width`, `distribution`
  - Fixed variables: `central_value`
  - Type A and result variables are not included.
- Empty cells are ignored (existing value is kept).
- Number validation uses `Decimal`; invalid input blocks apply and shows a warning.
- When a Type B `distribution` is changed:
  - `degrees_of_freedom` is automatically set to `"inf"`.
  - `divisor` is auto-set:
    - Normal distribution: `"2"`
    - Other distributions: value from configured distribution divisor.
- When a Type B numeric value (`central_value` or `half_width`) is changed:
  - `degrees_of_freedom` is automatically set to `"inf"`.
  - `divisor` is auto-set by distribution (same rules as above).
  - If both `half_width` and `divisor` are valid and divisor is not zero:
    - `standard_uncertainty = half_width / divisor` is auto-calculated.

## Import Input Values from CSV or JSON

Use a header row for CSV. For JSON, use an array with one object per row, such as `[{"Set Point":"OFF","Reading":0.0000002}]`. The import fills input values for calibration points already defined in the project.

1. In **Variable Management**, select an input variable. Under **External data**, click **Import from CSV or JSON…** or **Edit reading settings…** for an existing mapping.
2. To register a file, use **Sources → Add**, select the new row, then click **Browse…**. Open the variable's mapping by double-clicking its row on the **Bindings** tab. **Tools → External Data Sources…** opens the same project-wide settings.
3. Select the data source, how to read the values, and the source column. Add row filters that compare a column with a literal value or a point attribute. Use **Point Attributes** to enter values such as a range or set point for each calibration point.
4. Click **Reload & Apply**, check the updated and skipped point counts, then save the project. **Apply Settings** updates the mapping settings without reading the file.

The `.cutp` stores the mappings and imported input values. Keep the source files available for later reloads. If a file changes, click **Reload & Apply** again. By default, points with missing data are skipped and retain their previous input values.

## Regression Tab Behavior
- Regression data is managed per model (add/copy/remove).
- Each model stores description, `x` unit, and `y` unit.
- Data table columns are `x`, `u(x)`, and `y`.
- CSV paste import is supported:
  - `x, u(x), y` or `x, y`
  - Fails when fewer than 2 valid points are provided
- Column-header click toggles ascending/descending sort.
- Main computed outputs:
  - intercept, slope, Significance F, residual standard deviation, `u(beta)`, and averages for `x`, `y`, `u(x)`, `u(y)`
- Inverse estimation table:
  - input column: `y0`
  - auto-calculated columns: `x0`, `u(x0)`
  - `x0` and `u(x0)` update when `y0` changes

## Correlation Matrix Editing Constraints
- Matrix is built only for input variables (result variables are excluded).
- Diagonal cells are always `1` and read-only.
- Only upper-triangle cells are editable.
- Lower-triangle cells mirror upper-triangle values and are read-only.
- Off-diagonal defaults are `0` (independent inputs).
- Values greater than `1` are rejected with a warning and reverted.

## Requirements
- Python 3.15.x (validated with 3.15.2)
- PySide6
- numpy
- sympy
- markdown

See `requirements.txt` for the install list.

## Setup
```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

Or use:
- `setup.bat`

## Run
```bash
python -m src
```

Or use:
- `run.bat`

## Configuration
Main settings are in `config.ini`.

Important sections:
- `[Calculation]`:
  - `precision`
- `[CalibrationPoints]`:
  - `min_count`, `max_count`
- `[UncertaintyRounding]`:
  - `significant_digits`, `rounding_mode`
- `[Language]`:
  - `current`, `use_system_locale`
- `[Distribution]`:
  - distribution divisors used in Type B conversion
- `[TValues]`:
  - coverage-factor lookup table

## Data Save Format
Project files are saved as JSON and include:
- document info
- equations
- calibration points (`value_names`, selected index)
- variables and result variables
- correlation coefficients
- variable values
- regression models

## Project Structure
```text
src/
  __main__.py
  main.py
  main_window.py
  tabs/
  dialogs/
  utils/
  i18n/
css/
  default.css
  custom.css
tests/
```

## Tests
```bash
python -m pip install -r requirements-dev.txt
pytest
```

## License
The application is licensed under the [MIT License](LICENSE). Third-party libraries, reference PDFs, and user-supplied materials retain their respective terms.

See [third-party notices](THIRD_PARTY_LICENSES.md), [original license texts](licenses/README.md), [sample attribution](examples/NOTICE.md), and the [license review](docs/license-review.md). External reference PDFs are kept locally and excluded from public source archives; their presence does not grant redistribution permission.
