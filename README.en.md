<div align="center">

<img src="pickett-runner/screenshots/pickett-icon.png" width="84" height="84" alt="Pickett Runner icon">

# Pickett Runner

**Iterative fitting, prediction, and run-tracking workbench for microwave rotational spectroscopy**

Windows x64 desktop app | SPFIT + SPCAT | Python & Edge WebView2

[简体中文](README.md) · English · [Download v2.0.0 Windows x64](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/tag/v2.0.0) · [**User Manual**](pickett-runner/README.en.md)

</div>

**Pickett Runner** is the central desktop tool of [`microwave-spectroscopy-toolkit`](https://github.com/qiransy/microwave-spectroscopy-toolkit), maintained by [qiransy](https://github.com/qiransy) and [Supaio](https://github.com/Supaio) to streamline iterative assignment workflows alongside **LLWP** in gas-phase rotational spectroscopy. Manage `LIN` / `PAR` / `INT` / `VAR`, track live **SPFIT** and **SPCAT** progress, archive every round's snapshots and diagnostics, and publish validated `current.cat` updates back to LLWP.

This repository also ships an open AI agent domain skill, [`microwave-spectroscopy-workflow`](skills/microwave-spectroscopy-workflow/SKILL.md), to assist with literature organization, conformer calculation summaries, and theory-vs-experiment checks.

## Quick Start

- **Standalone Windows x64 executable (recommended)**: Download `PickettRunner.exe` from the [v2.0.0 Release](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/tag/v2.0.0) (or [latest Releases](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/latest)). It **bundles** Python, `spfit.exe`, and `spcat.exe` and requires only the system Microsoft Edge WebView2 Runtime; see [User Manual · Installation and Launch](pickett-runner/README.en.md#installation-and-launch) for checksum and launch details.
- **Run from source**: Supports both the V2 WebView2 build and the legacy Tkinter entry point; obtaining `spfit.exe` and `spcat.exe` separately is required **only when running from source**. See [Run V2 from source](pickett-runner/README.en.md#run-v2-from-source) and [Legacy Tkinter source entry](pickett-runner/README.en.md#legacy-tkinter-source-entry) for dependencies and build commands.
- **Full guide**: See the [**Pickett Runner User Manual**](pickett-runner/README.en.md) for run modes, first-run walkthrough, diagnostics, history reuse, and validated `CAT` recovery.

## Highlights

- **Three modes, live progress, and job cancellation**: Run combined fit-and-predict, fit-only, or predict-only workflows with live SPFIT / SPCAT progress, duplicate `LIN` confirmation, and on-demand cancellation.
- **PAR / INT working copies and preflight checks**: Edit parameter constraints, add parameters, or update INT frequency/J limits and temperature in working copies without touching original files; preflight checks input diffs, duplicates, quantum-number counts, and `NLINE` capacity.
- **History tracking, round reuse, and side-by-side comparison**: Archive snapshots, raw `FIT`/`VAR`/`CAT`, and logs per project; annotate rounds, reuse fitted parameters or earlier inputs (with the workspace showing its starting round), and export comparison diffs.
- **Safe catalog publishing and validated CAT recovery**: Atomically updates `current.cat` only after a successful prediction, preserving the prior catalog on failure and allowing validated archived catalogs to be restored and republished from history.
- **Bilingual UI, dual-archive compatibility, and offline use**: Switch between English and Simplified Chinese anytime in the header with saved preference and full compatibility with both `runs/` and legacy Chinese `运行记录/` layouts; core workflows run offline, with GitHub release checks in **About & Updates**.

## Interface Preview

The screenshot below was captured from the real `Pickett Runner v2.0.0` Windows interface (in Simplified Chinese) running an independent synthetic asymmetric rigid-top demo project (`rigid-top-demo`: 3 rounds, **24** transitions, microwave RMS **1.192 kHz**, normalized RMS **0.2891**, **158 CAT** lines).

<div align="center">
  <img src="pickett-runner/screenshots/v2-02-results.png" width="900" alt="Pickett Runner v2.0.0 Diagnostics and Results view in Simplified Chinese showing 3 timeline rounds, 1.192 kHz microwave RMS, convergence curve, residual radar, and residuals table">
  <br>
  <sub>Diagnostics &amp; Results view (shown in Simplified Chinese). See <a href="pickett-runner/README.en.md#interface-screenshots">User Manual · Interface Screenshots</a> for the Workspace &amp; Drafts screenshot and full workflow.</sub>
</div>

## AI Research Workflow Skill (Agent Skill)

This repository also includes an open-format AI agent domain skill, [`microwave-spectroscopy-workflow`](skills/microwave-spectroscopy-workflow/SKILL.md), designed to support:

- Literature search and [Zotero tagging](skills/microwave-spectroscopy-workflow/references/zotero-profile.md) for gas-phase rotational spectroscopy, molecular clusters, and microsolvation;
- Organizing CREST / Gaussian / ORCA conformer calculations while preserving original identifiers and energy conventions;
- Comparing calculated rotational constants, dipole components, and nuclear quadrupole tensors against SPFIT / SPCAT (Pickett Runner) fits;
- Progress reports, assignment evidence audits, and manuscript/figure presentation.

### Codex (project installation)

1. Download and extract this repository, or clone it with Git.
2. Copy the entire `skills/microwave-spectroscopy-workflow/` folder, including `references/`, into your project’s `.agents/skills/` directory. The resulting entry point is `<project>/.agents/skills/microwave-spectroscopy-workflow/SKILL.md`.
3. Open that project in Codex and start a new chat. Select `microwave-spectroscopy-workflow` from the skill picker. In the Codex CLI, use `/skills` to list skills.

For a first task, ask the skill to check the rotational-constant units, conformer identifiers, and energy conventions in a calculation summary. For running SPFIT / SPCAT: the `v2.0.0` Windows standalone executable bundles both programs; obtaining them separately is only required when running from source as described above.

### Antigravity (plugin)

```shell
git clone https://github.com/qiransy/microwave-spectroscopy-toolkit.git ~/.gemini/config/plugins/microwave-spectroscopy-toolkit
```

See the [skill guide](skills/microwave-spectroscopy-workflow/README.md#codex) for copy commands and verification. For general chemistry and materials writing/plotting skills, pair it with [chem-materials-research-kit](https://github.com/qiransy/chem-materials-research-kit).

## About this repository

Pickett Runner and microwave rotational spectroscopy research workflows form the core of this repository, with supporting assignment notes and theoretical material added over time.

- Maintained by [qiransy](https://github.com/qiransy) and [Supaio](https://github.com/Supaio)
- Thanks to the [LLWP project](https://github.com/Ltotheois/LLWP) and its developers for providing a Loomis–Wood visualization and line-assignment interface that complements Pickett Runner’s fitting and prediction workflow.
- Source entry points: [V2 desktop entry](pickett-runner/desktop.py) · [Legacy Tkinter source entry](pickett-runner/pickett_runner.py)
- Third-party programs: SPFIT and SPCAT were developed by H. M. Pickett. The `v2.0.0` Windows standalone executable bundles `spfit.exe` and `spcat.exe`; the source repository provides only the companion GUI source code and documentation, so running from source requires obtaining both executables separately. See [User Manual · References](pickett-runner/README.en.md#references).
