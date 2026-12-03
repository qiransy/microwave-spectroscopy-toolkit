# Pickett Runner V2 第二阶段联调契约

从项目目录运行 `python desktop.py`。本阶段沿用第一阶段的本机服务、桌面桥、`schema_version: 1` 和工作区请求头。以下路径相对于 `/api`。JSON 成功值在 `data` 中，错误在 `error.code` 和 `error.params` 中。示例均为虚构数据。[第一阶段契约](./v2-phase1.md) · [第二阶段 JSON 样例](./v2-phase2.examples.json)

## 能力与请求

| 新能力键 | 请求 | 成功结果 |
|---|---|---|
| `jobs.run` | `POST /jobs/run`，首次发 `{}`。`GET /jobs/{job_id}` 可查询最新状态 | 启动返回 202 和 Job，查询返回 200 和 Job |
| `jobs.cancel` | `POST /jobs/{job_id}/cancel`，可发 `{}` 或空正文 | 已受理返回 202 和 Job，已取消的重试返回 200 和 Job |
| `draft.write_ops` | `PUT /project/draft/{kind}`，正文为 `{"ops":[...]}` | 200、完整 Draft 和新 `ETag` |
| `runs.compare` | `POST /runs/compare`，`{run_a,run_b,lang?}` | 200，指标、逐文件差异、参数前后对照、可导出文本 |
| `runs.reuse` | `POST /runs/{run_id}/reuse`，`{kind,include_lin?}` | 200，完整 Workspace |
| `runs.publish` | `POST /runs/{run_id}/publish`，可发 `{}` 或空正文 | 200，`run_id,publish_state,current_published_run_id,current_cat_exists` |
| `runs.meta` | `PATCH /runs/{run_id}/meta`，提交 `note,pinned,tags` 中至少一项 | 200，更新后的 RunSummary |

每个请求都带 `X-Pickett-Token` 和 `X-Pickett-Workspace`。会话级 SSE 仍按第一阶段的 `fetch` 方式连接。能力数组顺序没有含义。新能力与原有的可执行文件探测、业务诊断和原生桥能力分别判断。

## 启动、取消与恢复

1. 预检可供展示。启动接口仍用提交时的有效输入和配置进行检查。缺少必要文件、程序或存在阻塞诊断时返回 `422 job.preflight_failed`，`params.preflight` 为完整预检对象。
2. LIN 有重复时，首次启动返回 `409 job.duplicates_confirmation_required`，同时给出 `params.confirmation_id,duplicate_count,duplicates`。展示条目及行号，用户确认后发 `{"allow_duplicates":true,"confirmation_id":"…"}`。确认只对本工作区、本批有效输入字节、完整计算配置及父轮次有效，十分钟内可用一次。内容变动且仍有重复会产生新的待确认响应。若重复已消失，返回 `409 job.confirmation_stale`，可重新发 `{}`。得到 202 后按 `job_id` 查询，避免再次提交同一计算。
3. 接受时返回的 Job 已有 `job_id,project_id,run_id,parent_run_id,state,stage,error_info`。`state` 依次为 `queued → running → done/failed`。取消可从 `queued/running` 进入 `cancelling → cancelled`。`stage` 初始为 `null`，执行时为 `preparing/spfit/spcat/publishing` 之一，只经过本模式所需阶段。用于继续任务或展示错误的 `parent_run_id/error_info` 可为 `null`。
4. 同一项目包括不同 V2 实例共用一个写锁。重复启动返回 `409 job.busy`，`params.job_id` 指示占用任务（手动发布期间可为空）。切到其他项目后原任务继续。重开原项目会获得新工作区，`Workspace.active_job_id` 可用于恢复进度。在持有子进程的实例中取消，其他实例可查询状态，其取消请求返回 `409 job.other_session`。本会话或重启后均可查已归档任务。
5. 取消只作用于该任务启动的子进程。替换 `current.cat` 前受理的取消保留原文件及文件标识。目录文件已提交或任务已结束时返回 `409 job.too_late_to_cancel`，随后查询任务和历史。V2 历史对取消给出 `status_id:"cancelled"`，磁盘归档保留 v1 能识别的失败状态，并增记 `outcome:"cancelled"`。如服务异常退出，重开项目时核验尚未完成的发布记录，并将遗留的 V2 运行标记为 `job.interrupted`。
6. `job.stage` 事件的 `data` 是 Job。`job.finished` 的 `data` 另含 `outcome`，值与终态 `state` 相同。按外层 `project_id` 和内部 `job_id` 过滤。写入终态后发布一次 finished。收到事件后刷新历史和发布指针。错过事件可用当前工作区、任务 GET 和历史重取状态。磁盘不能保存终态时，任务查询可返回 `job.persistence_failed`，再次打开项目会尝试恢复。

前端可以在启动任务前建立 SSE 连接。若终态事件早于启动响应到达，用返回的 `job_id` 查询一次即可取得最终状态。

## 结构化工作副本

沿用 GET 原样保存的带引号 `ETag`。PUT 必须带 `If-Match`。一次请求提交 `text` 或非空的 `ops` 数组（至多 256 项）。同一批按顺序应用，行号从 1 起算，后续操作使用前一步的行号。整批成功后才保存工作副本。锁冲突仍为 `412 draft.changed`，应保留本地编辑内容。

| kind | op | 字段 |
|---|---|---|
| par | `set_value` 或 `set_constraint` | `line_no,value`。数字可按原始记法传字符串，例如 `"1D-37"` |
| par | `add_parameter` | `code,value,constraint,comment?`。code 是带可选正负号的十进制字符串。在最后一条参数后插入，同时更新 NPAR |
| int | `set_int_field` | `field,value`。field 是 `fqlim/fend/temp` 之一 |

须同时满足能力键和 `Draft.structured_editable`。遇不明格式、LIN 结构化操作或新增参数需要调整尾部协方差等附加数据时，返回 `422 draft.text_only`。不可表示的注释返回 `422 draft.encoding`。每次只替换目标字节，保留原文件、BOM、其他列、注释和原有行尾。固定、放开及关联状态以返回的 PAR 参数行为准。

## 历史操作与血缘

- 比较严格按调用顺序计算 B − A。`delta` 包含 `rms_mhz,rms_khz,lines`，任一侧指标未知时该项为 `null`。`inputs` 固定含 `lin/par/int/var`，按归档输入字节给出 `same/changed/added/removed/absent` 和 `unified_diff` 字符串。只有编码、BOM 或行尾等字节差异、解码逐行相同时 `byte_only=true`。两侧都可解析时优先比较拟合 PAR，其次比较输入 PAR，`parameter_source` 为 `fit/input/null`。以代码和出现序号对齐，缺失一侧的行用 `null`，`delta_value` 为数值之差。`export_text` 可直接交给现有 `save_text` 桥。
- `fitted_par` 要求历史轮次 `fit_ok`，使用其拟合 PAR 及可用的 VAR。后续预测曾失败也可复用已成功的拟合。`inputs` 恢复归档模式和对应输入。省略 `include_lin` 时保留现有可用 LIN（包括草稿），无可用 LIN 时使用归档。`true` 指定归档，`false` 保留当前选择。`include_lin` 仅用于 `inputs`。成功后返回的 Workspace 含 `parent_run_id`。修改相同输入的工作副本保留血缘，重新选择无关的模型输入会清除血缘。
- 手动发布使用所选轮次的已完成预测 CAT。先校验记录格式、可用的归档计数和摘要，再原子替换，并以 SHA-256 和文件标识核验发布指针。活动任务占用项目时返回 `409 job.busy`。不存在可用预测时为 `publish.unavailable`，归档和已有校验字段不符时为 `publish.archive_changed`。CAT 被其他程序替换使核验失配时返回 `409 publish.unmatched`，应重取 `GET /runs`。`published` 表示曾经发布，界面上当前发布项只看 `current_published_run_id`。
- PATCH 标记允许 `note:string,pinned:boolean,tags:string[]`。标签去重并保留顺序。新历史摘要和详情的 `summary` 均含 `tags`，默认为 `[]`。此接口的备注和标记保存于独立文件。原始计算备注、输入、FIT 和旧版文本导出保持其归档内容。

Windows 中 LLWP 短暂占用目标文件时，服务会在原子替换前短暂重试。若占用持续，返回 `409 publish.in_use` 并保留原 CAT，释放占用后可重试原轮次。

## 验收

`python -m unittest discover -s tests -v` 覆盖第一阶段、任务调度、真实测试子进程取消、重复确认、发布提交前后竞态、混合归档及结构化写入。用 Python 3.12+ 的 Windows 环境运行 `python tests/smoke_desktop.py` 可验证现有 WebView2 客户端。若设置 `PICKETT_TEST_ENGINE_DIR` 为本机 SPFIT/SPCAT 目录，`PICKETT_TEST_HCO_DIR` 为含 `hco.par/hco.lin/hco.int` 的 HCO 参考样例目录，同一测试命令还会通过真实 HTTP 接口验证三种原生计算模式及回滚发布。测试复制样例至独立临时项目。
