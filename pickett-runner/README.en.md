<div align="center">

<img src="screenshots/pickett-icon.png" width="72" height="72" alt="Pickett Runner icon">

# Pickett Runner User Guide

[Repository home](../README.en.md) · [简体中文](README.md) · English · [Download v2.0.0 Windows x64 (Releases)](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/tag/v2.0.0)

</div>

Pickett Runner is a Windows desktop app for SPFIT and SPCAT. V2 uses Python and Microsoft Edge WebView2, supports live switching between English and Simplified Chinese, tracks real-time fitting/prediction progress with job cancellation, and integrates smoothly with line-assignment tools such as LLWP.

## Run modes

| Mode | Required inputs | Purpose |
| --- | --- | --- |
| Fit and update prediction (拟合并更新预测谱) | LIN, PAR, INT | Run SPFIT, pass the fitted VAR directly to SPCAT, and generate an updated CAT file while preserving the last published `current.cat` if prediction fails. |
| Fit only (只拟合) | LIN, PAR | Obtain a fit report and updated model parameters. |
| Predict only (只预测) | VAR, INT | Calculate predictions from existing model parameters. |

## Installation and quick start

### Standalone v2.0.0 Windows x64 executable (recommended)

Download the Windows x64 single-file `PickettRunner.exe` from the [v2.0.0 Release](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/tag/v2.0.0) (or [latest Releases](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/latest); SHA-256: `f496e1b6b0294c166a08552fff2cb1f210d7e57070594345a47c15d84bd73b75`) and double-click to run. The `v2.0.0` Windows standalone executable **bundles** Python, `spfit.exe`, and `spcat.exe`, so no separate SPFIT/SPCAT download is needed; it requires only the system-installed Microsoft Edge WebView2 Runtime (replace the executable manually to upgrade).

### Run V2 from source

Obtaining `spfit.exe` and `spcat.exe` separately from their legitimate distribution source is required **only when running from source** (place them in `pickett-runner/`). Install Python 3.12 or later, Node.js with npm, and Microsoft Edge WebView2 Runtime on Windows, then run from `pickett-runner/`:

```shell
python -m pip install -r requirements-desktop.txt
cd web
npm ci
npm run build
cd ..
python desktop.py
```

For a build-free lightweight option, the legacy v1 Tkinter source entry point remains available (Python 3.10+ with Tkinter; no Node.js or WebView2 required; searches parent directories independently for `spfit.exe` and `spcat.exe`, and also supports console-free launch via `pythonw.exe`):

```shell
python pickett_runner.py
```

### Basic workflow

1. Select an existing project directory in the project bar and choose the `LIN`, `PAR`, `INT`, or `VAR` files required for the selected mode in Workspace & Drafts (switch between English and Simplified Chinese anytime in the header).
2. Check preflight diagnostics for input files, line diffs, duplicate records, optional quantum-number checks, and `NLINE` capacity. Use working copies to adjust PAR parameters/constraints, add parameters, or update INT frequency limit (FQLIM), J limit (FEND), and temperature (TEMP).
3. Click Run in the top-right corner; track real-time SPFIT/SPCAT progress, confirm duplicate `LIN` records, or cancel active jobs. Inspect fit metrics, residuals, and fitted parameters in Diagnostics.
4. If automatic publication is enabled, load the updated `current.cat` in LLWP for the next assignment round, or restore and republish a validated archived catalog from history.

See the [official LLWP guide](https://llwp.astro.uni-koeln.de/docs.html) for installation, loading spectra and line lists, and saving assignments.

## Screenshots (v2.0.0)

The screenshots below were captured from the real `Pickett Runner v2.0.0` Windows interface (in Simplified Chinese) running an independent synthetic asymmetric rigid-top demo project (`rigid-top-demo`).

### Workspace & Drafts

![Pickett Runner v2.0.0 Workspace and Drafts view in Simplified Chinese showing live preflight summary, LIN/PAR/INT bindings, quantum-number validation, and working-copy editor](screenshots/v2-01-input.png)

Live preflight shows **24** `LIN` transitions, **4** `PAR` parameters (`NPAR = 4`), and an `INT` frequency limit of `40 GHz` (`FEND 8`, `TEMP 3 K`), with quantum-number validation set to 3 labels per level and the working-copy editor docked below for PAR, INT, or LIN edits.

### Diagnostics & Results

![Pickett Runner v2.0.0 Diagnostics and Results view in Simplified Chinese showing 3 timeline rounds, 1.192 kHz microwave RMS, convergence curve, residual radar, and residuals table](screenshots/v2-02-results.png)

The iteration timeline tracks 3 fitting rounds, with round 3 (`★ current.cat`, centrifugal distortion released) fitting **24 transitions** down to a microwave RMS of **1.192 kHz** (normalized RMS **0.2891**) and **158 CAT** lines. The main canvas shows quick actions, summary KPI cards, the convergence curve, residual radar, and the filterable residuals table.

## Files and projects

- Each project keeps numbered input snapshots, fitting output, prediction files, and logs in its own run-history directory (`runs/` for new English projects, with full backward compatibility for existing Chinese `运行记录/` archives).
- PAR and INT edits apply to working copies while preserving the original input files; unrun draft edits and notes can be saved across sessions.
- Annotate rounds in history, reuse fitted PAR and VAR, or reuse inputs from a previous round with the workspace showing its starting point; use Compare to inspect and copy or export diffs across metrics, parameters, and archived inputs.
- Quantum-number count checking is optional; exact duplicate entries prompt for confirmation, and same-frequency blends are reported in preflight checks.
- Automatic publication updates `current.cat` atomically only after a successful prediction, preserving the previous catalog on failure; you can also restore and republish a validated archived catalog from history.
- Switch between English and Simplified Chinese anytime in the header with saved preference and legacy settings compatibility. Check stable GitHub releases in **About & Updates**; fitting, prediction, and history browsing work offline.

Source entry points: [V2 desktop entry](desktop.py) · [Legacy Tkinter source entry](pickett_runner.py).

## Third-party programs

SPFIT and SPCAT were developed by H. M. Pickett. The `v2.0.0` Windows standalone executable bundles `spfit.exe` and `spcat.exe`; the source repository contains only the companion interface source code, icon, and documentation, so obtaining `spfit.exe` and `spcat.exe` separately from their legitimate distribution source is required only when running from source. Consult the original program documentation for parameter codes and Hamiltonian definitions.

## References

H. M. Pickett, *The fitting and prediction of vibration-rotation spectra with spin interactions*, Journal of Molecular Spectroscopy **148**, 371–377 (1991).

L. Bonah, O. Zingsheim, H. S. P. Müller, J.-C. Guillemin, F. Lewen, S. Schlemmer, [*LLWP—A new Loomis-Wood software at the example of Acetone-13C1*](https://doi.org/10.1016/j.jms.2022.111674), Journal of Molecular Spectroscopy **388**, 111674 (2022).

Maintained by [qiransy](https://github.com/qiransy) and [Supaio](https://github.com/Supaio).

Thanks to the [LLWP project](https://github.com/Ltotheois/LLWP) and its developers for providing a Loomis–Wood visualization and line-assignment interface that complements Pickett Runner’s fitting and prediction workflow.
