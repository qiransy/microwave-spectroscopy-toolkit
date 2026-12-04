<div align="center">

<img src="screenshots/pickett-icon.png" width="72" height="72" alt="Pickett Runner 图标">

# Pickett Runner 使用说明

[仓库首页](../README.md) · 简体中文 · [English](README.en.md) · [下载 v2.0.0 Windows x64（Releases）](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/tag/v2.0.0)

</div>

Pickett Runner 是用于 Pickett SPFIT 和 SPCAT 的 Windows 桌面端辅助工具。V2 基于 Python 与 Microsoft Edge WebView2 构建，支持英文与简体中文实时切换，可在运行期间跟踪拟合/预测进度并取消任务，适合与 LLWP 等谱线归属工具配合使用。

## 运行方式

| 模式 | 输入文件 | 输出与用途 |
| --- | --- | --- |
| 拟合并更新预测谱 | LIN、PAR、INT | SPFIT 拟合后使用当轮生成的 VAR 立即调用 SPCAT，得到新的 CAT；预测失败时保留上一份成功发布的 `current.cat`。 |
| 只拟合 | LIN、PAR | 查看拟合报告和更新后的模型参数。 |
| 只预测 | VAR、INT | 根据现有参数计算预测线表。 |

## 安装与快速上手

### 直接运行 v2.0.0 Windows x64 独立版（推荐）

前往 [v2.0.0 Release](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/tag/v2.0.0)（或 [最新 Releases](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/latest)）下载 Windows x64 单文件版 `PickettRunner.exe`（SHA-256：`f496e1b6b0294c166a08552fff2cb1f210d7e57070594345a47c15d84bd73b75`）后双击即可运行。`v2.0.0` Windows 独立版**已内置** Python、`spfit.exe` 与 `spcat.exe`，无需额外准备解谱程序，仅依赖系统已安装的 Microsoft Edge WebView2 Runtime；升级时下载新版替换即可。

### 从源码运行 V2

只有从源码运行时，才需要从原程序合法来源自行准备 `spfit.exe` 与 `spcat.exe` 并放入 `pickett-runner/`。安装 Windows 版 Python 3.12 或更高版本、Node.js（含 npm）与 Microsoft Edge WebView2 Runtime 后，在 `pickett-runner/` 目录运行：

```shell
python -m pip install -r requirements-desktop.txt
cd web
npm ci
npm run build
cd ..
python desktop.py
```

如需免构建轻量运行，仍可使用旧版 Tkinter 源码入口（Python 3.10+ 含 Tkinter，无需 Node.js 与 WebView2；源码运行时也会分别在上级目录查找 `spfit.exe` 与 `spcat.exe`，也可用 `pythonw.exe` 无控制台启动）：

```shell
python pickett_runner.py
```

### 运行操作

1. 在顶部项目栏选择已有项目目录；在「输入与草稿」按运行模式指定 `LIN`、`PAR`、`INT` 或 `VAR`（可在顶栏随时切换中英文）。
2. 在输入预检中核对输入文件、线数增删、重复记录、量子数个数与 `NLINE` 容量；如需微调，可在工作副本中修改 PAR 参数/约束、新增参数，或调整 INT 的频率上限（FQLIM）、角动量上限（FEND）与温度（TEMP）。
3. 点击右上角运行按钮；执行期间可查看 SPFIT/SPCAT 实时进度、确认重复 `LIN` 记录或随时取消任务，完成后在「诊断与结果」查看拟合指标、逐线残差与参数结果。
4. 若启用自动发布，将更新后的 `current.cat` 加载至 LLWP 继续下一轮谱线归属；也可从历史轮次恢复并重新发布经过校验的归档 `CAT`。

LLWP 的安装、谱图与线表导入、归属及保存见 [LLWP 官方使用指南](https://llwp.astro.uni-koeln.de/docs.html)。

## 界面示例（v2.0.0）

以下截图实机采自 `Pickett Runner v2.0.0` Windows 简体中文界面，使用独立生成的合成刚性非对称陀螺演示项目（`rigid-top-demo`）。

### 输入与草稿

![v2.0.0 简体中文输入与草稿界面：展示实时输入预检、LIN/PAR/INT 文件绑定、量子数校验与工作副本编辑器](screenshots/v2-01-input.png)

顶部「实时输入预检」显示当前已绑定 **24 条** LIN 线表、PAR 模型含有 **4 个参数（`NPAR = 4`）**、INT 上限为 `40 GHz`（`FEND 8`、`TEMP 3 K`）；量子数校验设置为每个能级 3 项，下方可直接在工作副本编辑器中修改 PAR、INT 或 LIN。

### 诊断与结果

![v2.0.0 简体中文诊断与结果界面：展示 3 轮迭代时间线、1.192 kHz 微波 RMS、收敛曲线、残差雷达与逐线残差明细](screenshots/v2-02-results.png)

左侧迭代时间线共 3 轮，第 3 轮（`★ current.cat`）放开离心畸变项后拟合 24 条谱线，微波 RMS 收敛至 **1.192 kHz**（归一化 RMS **0.2891**），生成 **158 条** CAT 预测谱线。右侧提供操作栏、关键指标卡、迭代收敛曲线、逐线残差雷达与可筛选排序的逐线残差明细。

## 文件与项目管理

- 每个项目在自己的归档目录保存输入快照、拟合文件、预测文件和运行日志（中文界面及旧版项目为 `运行记录/`，新建英文项目为 `runs/`，两边目录可并存且完全兼容）。
- 编辑 PAR、INT 时采用本轮工作副本，原始输入文件保留，未运行的编辑草稿和备注支持跨会话保存。
- 支持为历史轮次添加标注、沿用拟合后的 PAR 与 VAR，或复用指定轮次的历史输入并在工作区显示当前起点轮次；可在「两轮对比」查看指标、参数与归档输入差异，并一键复制或导出比较报告。
- 检查每态量子数个数是可选的；完全重复记录会提示确认，同频不同量子数记录可用于进一步核对。
- 自动发布仅在预测成功后原子更新 `current.cat`，预测失败时保留上一份成功发布版本；也可从历史轮次恢复并重新发布经过校验的归档 `CAT`。
- 顶栏支持英文与简体中文实时切换并记住偏好，兼容旧版项目配置；可在「关于与更新」查看 GitHub 最新正式版并跳转下载，拟合、预测和历史浏览可离线使用。

源码入口：[V2 桌面入口](desktop.py) · [旧版 Tkinter 源码入口](pickett_runner.py)。

## 第三方程序

SPFIT 和 SPCAT 由 H. M. Pickett 开发。`v2.0.0` Windows 独立版已内置 `spfit.exe` 与 `spcat.exe`；源码仓库仅包含辅助界面源代码、图标及说明文档，只有从源码运行时才需要从原程序合法来源自行准备 `spfit.exe` 与 `spcat.exe`。参数编码和具体哈密顿量定义请参照原程序文档。

## 参考文献

H. M. Pickett, *The fitting and prediction of vibration-rotation spectra with spin interactions*, Journal of Molecular Spectroscopy **148**, 371–377 (1991).

L. Bonah, O. Zingsheim, H. S. P. Müller, J.-C. Guillemin, F. Lewen, S. Schlemmer, [*LLWP—A new Loomis-Wood software at the example of Acetone-13C1*](https://doi.org/10.1016/j.jms.2022.111674), Journal of Molecular Spectroscopy **388**, 111674 (2022).

维护者：[qiransy](https://github.com/qiransy)、[Supaio](https://github.com/Supaio)

感谢 [LLWP 项目](https://github.com/Ltotheois/LLWP)及其开发团队提供基于 Loomis–Wood 图的谱线可视化与指认界面，与 Pickett Runner 的拟合和预测流程相配合。
