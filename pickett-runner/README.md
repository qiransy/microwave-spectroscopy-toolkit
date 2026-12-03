<div align="center">

<img src="screenshots/pickett-icon.png" width="72" height="72" alt="Pickett Runner 图标">

# Pickett Runner 使用说明

[仓库首页](../README.md) · 简体中文 · [English](README.en.md) · [下载 Windows 版（Releases）](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/latest)

</div>

Pickett Runner 是用于 SPFIT 和 SPCAT 的 Windows 图形化辅助工具。V2 使用 Python 和 Edge WebView2，支持简体中文与英文切换，可与 LLWP 等谱线归属工具配合。

## 运行方式

| 模式 | 输入文件 | 输出与用途 |
| --- | --- | --- |
| 拟合并更新预测谱 | LIN、PAR、INT | SPFIT 拟合后使用当轮生成的 VAR 立即调用 SPCAT，得到新的 CAT；预测失败时保留上一份成功发布的 `current.cat`。 |
| 只拟合 | LIN、PAR | 查看拟合报告和更新后的模型参数。 |
| 只预测 | VAR、INT | 根据现有参数计算预测线表。 |

## 安装与快速上手

### 直接运行 Windows 独立版（推荐）

下载 Windows x64 单文件版 `PickettRunner.exe`，双击即可运行。程序内置 Python、SPFIT 和 SPCAT，使用系统安装的 Edge WebView2 Runtime。[GitHub Releases](https://github.com/qiransy/microwave-spectroscopy-toolkit/releases/latest)

### 从源码运行 V2

安装 Windows 版 Python 3.12 或更高版本、Node.js（含 npm）和 Edge WebView2 Runtime。将合法获取的 `spfit.exe` 和 `spcat.exe` 放在 `pickett-runner/`，然后在该目录运行以下命令。

```shell
python -m pip install -r requirements-desktop.txt
cd web
npm ci
npm run build
cd ..
python desktop.py
```

V1 Tkinter 入口为 `python pickett_runner.py`。

### 运行操作

1. 在项目栏选择已有项目目录。在「输入与草稿」指定当前模式所需的 `LIN`、`PAR`、`INT` 或 `VAR`。
2. 核对线数、重复记录、量子数和 `NLINE`。可在工作副本中修改 PAR 约束、新增参数，或调整 INT 的 FQLIM、FEND 和 TEMP。
3. 点击右上角运行按钮，运行中可取消。在「诊断与结果」查看拟合指标、逐线残差和参数。
4. 若启用了自动发布，将新的 `current.cat` 加载到 LLWP，进行下一批谱线归属。

LLWP 的安装、谱图与线表导入、归属及保存见 [LLWP 官方使用指南](https://llwp.astro.uni-koeln.de/docs.html)。

## 界面示例

以下 v1 截图来自 Homo-3 两个隧穿态的实际解谱记录。

### 运行与输入

![运行与输入](screenshots/01-input.png)

当前项目的线表含有 153 条记录，模型含有 14 个参数，每个能级使用 4 个量子数标签。运行按钮固定在右上角，底部「输入预检摘要」实时展示各输入文件状态。

### 记录与结果

![记录与结果](screenshots/02-results.png)

共 33 轮拟合，最后一轮的微波 RMS 为 4.251 kHz，并标出当前发布的 `★ current.cat`。下方指标条与逐线报告展示第 004 轮的实测频率、计算频率、残差及 CAT 条数；支持双击列表打开原始 `FIT`，以及按住 `Ctrl` 选中两轮比较差异、一键复制或导出摘要。

## 文件与项目管理

- 每个项目在自己的归档目录保存输入快照、拟合文件、预测文件和运行日志（中文界面及旧版项目为 `运行记录/`，新建英文项目为 `runs/`，两边目录可并存且完全兼容）。
- 编辑 PAR、INT 时采用本轮工作副本，原始输入文件保留，未运行的编辑草稿和备注支持跨会话保存。
- 在历史记录中可沿用拟合的 PAR 与 VAR，或以指定轮次的输入为起点。在「两轮对比」查看指标、输入和参数差异，可复制或导出比较报告。
- 检查每态量子数个数是可选的；完全重复记录会提示，同频不同量子数记录可用于进一步核对。
- 自动发布仅在预测成功后更新 `current.cat`。也可在历史结果中将通过验证的归档 CAT 重新发布到 `current.cat`。
- 在「关于与更新」可检查 GitHub 正式版。拟合、预测和历史浏览可离线使用。

## 第三方程序

SPFIT 和 SPCAT 由 H. M. Pickett 开发。本仓库包含辅助界面源代码及图标等材料，SPFIT 与 SPCAT 可执行文件需独立获取。参数编码和具体哈密顿量定义请参照原程序文档。

## 参考文献

H. M. Pickett, *The fitting and prediction of vibration-rotation spectra with spin interactions*, Journal of Molecular Spectroscopy **148**, 371–377 (1991).

L. Bonah, O. Zingsheim, H. S. P. Müller, J.-C. Guillemin, F. Lewen, S. Schlemmer, [*LLWP—A new Loomis-Wood software at the example of Acetone-13C1*](https://doi.org/10.1016/j.jms.2022.111674), Journal of Molecular Spectroscopy **388**, 111674 (2022).

维护者：[qiransy](https://github.com/qiransy)
