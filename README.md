<div align="center">

<img src="pickett-runner/screenshots/pickett-icon.png" width="84" height="84" alt="Pickett Runner 图标">

# Pickett Runner

**微波转动光谱 · 迭代拟合、预测与留痕工作台**

Windows x64 桌面端｜SPFIT + SPCAT｜Python · Edge WebView2

简体中文 · [English](README.en.md) · [下载 v2.0.0 Windows x64](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/tag/v2.0.0) · [**使用手册**](pickett-runner/README.md)

</div>

**Pickett Runner** 是 [`microwave-spectroscopy-toolkit`](https://github.com/qiransy/microwave-spectroscopy-toolkit) 仓库的核心桌面工具，由 [qiransy](https://github.com/qiransy)、[Supaio](https://github.com/Supaio) 维护，配合 **LLWP** 开展气相微波转动光谱的日常迭代指认。你可以在同一工作台中管理 `LIN` / `PAR` / `INT` / `VAR`、实时跟踪 **SPFIT 拟合**与 **SPCAT 预测**、留存每轮快照与诊断报告，并将校验通过的 `current.cat` 交回 LLWP 进行下一轮指认。

仓库同时内置面向气相微波光谱研究的 AI Agent 领域技能 [`microwave-spectroscopy-workflow`](skills/microwave-spectroscopy-workflow/SKILL.md)，用于辅助文献管理、构象计算整理与理论—实验参数对照。

## 快速开始

- **Windows x64 独立版（推荐）**：前往 [v2.0.0 Release](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/tag/v2.0.0)（或 [最新 Releases](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/latest)）下载 `PickettRunner.exe`。该独立版**已内置** Python、`spfit.exe` 与 `spcat.exe`，仅依赖系统 Microsoft Edge WebView2 Runtime；文件校验（SHA-256）与启动说明见 [使用手册 · 获取与启动](pickett-runner/README.md#获取与启动)。
- **从源码运行**：支持 V2 WebView2 桌面端与旧版 Tkinter 源码入口；**只有从源码运行时**需自行准备 `spfit.exe` 与 `spcat.exe`。依赖与构建命令见 [从源码运行 V2](pickett-runner/README.md#从源码运行-v2) 及 [旧版 Tkinter 源码入口](pickett-runner/README.md#旧版-tkinter-源码入口)。
- **详细操作指南**：运行模式、首次运行、结果诊断、历史复用与已校验 `CAT` 恢复流程见 [**Pickett Runner 使用手册**](pickett-runner/README.md)。

## 核心亮点

- **三模式运行、实时进度与可取消**：串联「拟合并更新预测谱」「只拟合」「只预测」，实时查看 SPFIT / SPCAT 执行进度、确认重复 `LIN` 记录并支持随时取消任务。
- **PAR / INT 工作副本与实时预检**：在工作副本中编辑参数约束、新增参数及调整 INT 频率/角动量上限与温度而不改动原文件；运行前自动检查输入差异、重复记录、量子数个数与 `NLINE` 容量。
- **项目留痕、历史复用与两轮对比**：按项目归档每轮快照、原始 `FIT`/`VAR`/`CAT` 与日志，支持标注轮次、沿用拟合结果或复用历史输入（工作区显示起点轮次），并在对比页导出两轮差异报告。
- **安全发布与已校验 CAT 恢复**：仅在预测成功后原子更新 `current.cat`；预测失败时保留上一份可用版本，也可从历史轮次一键恢复并重新发布经过校验的归档 `CAT`。
- **中英切换、双归档兼容与离线可用**：顶栏实时切换简体中文与英文并保存偏好，同时兼容旧版配置与 `运行记录/`、`runs/` 双目录；核心解谱完全离线运行，可在「关于与更新」查询 GitHub 最新正式版。

## 界面预览

以下截图实机采自 `Pickett Runner v2.0.0` 简体中文界面（独立合成刚性非对称陀螺演示项目 `rigid-top-demo`：共 3 轮，拟合 **24 条**谱线，微波 RMS **1.192 kHz**，归一化 RMS **0.2891**，预测谱 CAT **158 条**）。

<div align="center">
  <img src="pickett-runner/screenshots/v2-02-results.png" width="900" alt="Pickett Runner v2.0.0 简体中文诊断与结果界面：展示 3 轮迭代时间线、1.192 kHz 微波 RMS、收敛曲线、残差雷达与逐线残差明细">
  <br>
  <sub>「诊断与结果」实机界面。「输入与草稿」界面及全部流程说明见 <a href="pickett-runner/README.md#界面实机图">使用手册 · 界面实机图</a>。</sub>
</div>

## AI 科研工作流技能（Agent Skill）

本仓库同时内置面向气相微波转动光谱的开放 AI Agent 领域技能 [`microwave-spectroscopy-workflow`](skills/microwave-spectroscopy-workflow/SKILL.md)，用于规范化辅助：

- 气相转动光谱、团簇与微溶剂化的文献调研与 [Zotero 标签管理](skills/microwave-spectroscopy-workflow/references/zotero-profile.md)；
- CREST / Gaussian / ORCA 构象计算结果整理（保留原始编号与能量口径，不替研究者擅自筛选候选）；
- 理论转动常数、偶极矩、核四极张量与 SPFIT / SPCAT（Pickett Runner）拟合结果的规范对照；
- 组会进展报告、论文指认证据边界审查与图表专业表达。

### Codex（项目级安装）

1. 下载并解压本仓库，或用 Git 克隆。
2. 将完整的 `skills/microwave-spectroscopy-workflow/` 文件夹复制到课题目录的 `.agents/skills/`，保留其中的 `references/`。最终入口为 `<课题目录>/.agents/skills/microwave-spectroscopy-workflow/SKILL.md`。
3. 在 Codex 中打开该课题目录并开启新对话，从 Skill 选择器选用 `microwave-spectroscopy-workflow`（CLI 中可用 `/skills` 查看）。

可以先请 Codex 用该技能核对一份计算结果的转动常数单位、构象编号和能量口径。若需运行 SPFIT / SPCAT：`v2.0.0` Windows 独立版已内置这两个程序，只有从源码运行时才需要按上方说明自行准备。

### Antigravity（插件）

```shell
git clone https://github.com/qiransy/microwave-spectroscopy-toolkit.git ~/.gemini/config/plugins/microwave-spectroscopy-toolkit
```

复制命令与验证步骤见 [技能使用说明](skills/microwave-spectroscopy-workflow/README.md#codex)。如需搭配通用化学/材料论文读写与绘图技能，可配合使用 [chem-materials-research-kit](https://github.com/qiransy/chem-materials-research-kit)。

## 关于本仓库

本仓库以 **Pickett Runner** 与微波转动光谱研究工作流为核心，后续会逐步补充与解谱实践、理论背景相关的资料。

- 维护者：[qiransy](https://github.com/qiransy)、[Supaio](https://github.com/Supaio)
- 感谢 [LLWP 项目](https://github.com/Ltotheois/LLWP)及其开发团队提供基于 Loomis–Wood 图的谱线可视化与指认界面，与 Pickett Runner 的拟合和预测流程相配合。
- 源码入口：[V2 桌面入口](pickett-runner/desktop.py) · [旧版 Tkinter 源码入口](pickett-runner/pickett_runner.py)
- 第三方程序说明：SPFIT 和 SPCAT 由 H. M. Pickett 开发。`v2.0.0` Windows 独立版已内置 `spfit.exe` 与 `spcat.exe`；源码仓库仅提供图形化辅助工具代码与文档，从源码运行时需自行从合法来源准备这两个程序。相关文献见 [使用手册 · 参考文献](pickett-runner/README.md#参考文献)。
