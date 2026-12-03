<div align="center">

<img src="screenshots/pickett-icon.png" width="72" height="72" alt="Pickett Runner icon">

# Pickett Runner User Guide

[Repository home](../README.en.md) · [简体中文](README.md) · English · [Download Windows EXE (Releases)](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/latest)

</div>

Pickett Runner is a Windows desktop app for SPFIT and SPCAT. V2 uses Python and Edge WebView2, offers English and Simplified Chinese, and works alongside line-assignment tools such as LLWP.

## Run modes

| Mode | Required inputs | Purpose |
| --- | --- | --- |
| Fit and update prediction (拟合并更新预测谱) | LIN, PAR, INT | Run SPFIT, pass the fitted VAR directly to SPCAT, and generate an updated CAT file while preserving the last published `current.cat` if prediction fails. |
| Fit only (只拟合) | LIN, PAR | Obtain a fit report and updated model parameters. |
| Predict only (只预测) | VAR, INT | Calculate predictions from existing model parameters. |

## Installation and quick start

### Standalone Windows executable (recommended)

Download and run `PickettRunner.exe` for Windows x64. The single file includes Python, SPFIT, and SPCAT and uses the system's installed Edge WebView2 Runtime. [GitHub Releases](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/latest)

### Run V2 from source

Install Python 3.12 or later, Node.js with npm, and Edge WebView2 Runtime. Place separately obtained `spfit.exe` and `spcat.exe` in `pickett-runner/`. Run the following commands from that directory.

```shell
python -m pip install -r requirements-desktop.txt
cd web
npm ci
npm run build
cd ..
python desktop.py
```

The v1 Tkinter entry point is `python pickett_runner.py`.

### Basic workflow

1. Select an existing project directory. Use Workspace & Drafts to choose the `LIN`, `PAR`, `INT`, or `VAR` files required by the selected mode.
2. Check the live preflight summary for line counts, diffs, duplicates, optional quantum-number checks, and `NLINE` capacity. Use the working-copy editor to adjust PAR constraints, add parameters, or change INT frequency limit (FQLIM), J limit (FEND), and temperature (TEMP).
3. Click the run button in the top-right corner. You can cancel a running job. Inspect fit metrics, residuals, and fitted parameters in Diagnostics.
4. If automatic publication is enabled, load the updated `current.cat` in LLWP for the next assignment round.

See the [official LLWP guide](https://llwp.astro.uni-koeln.de/docs.html) for installation, loading spectra and line lists, and saving assignments.

## Screenshots

The v1 screenshots show actual iterative assignments for the two-state tunneling system Homo-3.

### Run and input settings

![Input configuration](screenshots/01-input.png)

The current project contains 153 line records and a 14-parameter model, with four quantum-number labels per energy level. The run button is anchored at the top right, and the preflight summary card reports live input checks.

### Run history and results

![Run history and detailed results](screenshots/02-results.png)

The history contains 33 fitting rounds, with a final microwave RMS of 4.251 kHz and a `★ current.cat` marker on the active published round. The metrics strip and detailed report display round 004; double-click a round to open its raw `FIT` report, or hold `Ctrl` to select two rounds to compare, copy, or export.

## Files and projects

- Each project keeps numbered input snapshots, fitting output, prediction files, and logs in its own run-history directory (`runs/` for new English projects, with full backward compatibility for existing Chinese `运行记录/` archives).
- PAR and INT edits apply to working copies while preserving the original input files; unrun draft edits and notes can be saved across sessions.
- Reuse fitted PAR and VAR from a successful round or restore a selected round's inputs. Compare two rounds to review changes in metrics, inputs, and parameters, then copy or export the report.
- Quantum-number count checking is optional; exact duplicate entries and same-frequency blends are reported in preflight checks.
- Automatic publication updates `current.cat` atomically after a successful prediction. You can also publish a validated catalog from an archived round.
- Check for stable GitHub releases in About & Updates. Fitting, prediction, and browsing run history work offline.

## Third-party programs

SPFIT and SPCAT were developed by H. M. Pickett. This repository contains the graphical companion tool source code and icon only. Obtain the original executables separately and consult the original program documentation for parameter codes and Hamiltonian definitions.

## References

H. M. Pickett, *The fitting and prediction of vibration-rotation spectra with spin interactions*, Journal of Molecular Spectroscopy **148**, 371–377 (1991).

L. Bonah, O. Zingsheim, H. S. P. Müller, J.-C. Guillemin, F. Lewen, S. Schlemmer, [*LLWP—A new Loomis-Wood software at the example of Acetone-13C1*](https://doi.org/10.1016/j.jms.2022.111674), Journal of Molecular Spectroscopy **388**, 111674 (2022).

Maintained by [qiransy](https://github.com/qiransy).
