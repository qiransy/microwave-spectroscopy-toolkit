# Pickett Runner V2 第一阶段联调契约

运行、取消、结构化写入以及历史对比、复用和回滚发布见[第二阶段联调契约](./v2-phase2.md)。

本契约固定 `schema_version: 1` 的字段、请求头和桌面桥方法。第一阶段服务由 `server.py` 提供，Windows 桌面入口为 `desktop.py`。示例中的路径、轮次、光谱数据均为虚构，令牌值是占位符。[可直接读取的 JSON 样例](./v2-phase1.examples.json)

## 启动与验收

在 `pickett-runner/` 下使用 Windows Python 3.12 或更新版本。桌面需要 Edge WebView2 Runtime，纯内核和 HTTP 测试只需要标准库。首次运行时执行 `python -m pip install -r requirements-desktop.txt`。在 `web/` 下执行 `npm ci` 安装前端依赖、`npm run build` 生成正式页面，然后回到 `pickett-runner/`。

```powershell
python desktop.py
```

要改用 Vite 热更新，在单独的 PowerShell 窗口设置开发地址后启动。启动器负责选择后端端口和启动本次 Vite，不需要手动传入令牌。

```powershell
$env:PICKETT_DEV_ORIGIN = 'http://127.0.0.1:5173'
python desktop.py
```

运行 `python -m unittest discover -s tests -v` 可校验旧历史与第一阶段 HTTP 契约。安装桌面依赖后运行 `python tests/smoke_desktop.py` 会在隐藏窗口使用临时项目验证桌面桥、真实项目渲染、草稿冲突和磁盘 SSE，并在结束时关闭窗口。它遵循同一个 `PICKETT_DEV_ORIGIN` 开关。

## 静态资源与 Vite

| 场景 | 页面来源 | API 和令牌 |
|---|---|---|
| 正式版 WebView2 | 前端源码在 `pickett-runner/web/`，Vite 的 `base` 为 `/`，产物在 `web/dist/`。后端将随包的 `web/dist/index.html` 映射到 `/`，以 `dist/` 为静态根。 | 页面按相对路径请求 `/api/…`，令牌来自桌面桥。 |
| 源码版 WebView2 + Vite | 设置启动器环境变量 `PICKETT_DEV_ORIGIN=http://127.0.0.1:5173`。启动器先在 `127.0.0.1:0` 绑定后端，再从 `web/` 启动本次 Vite 子进程，待就绪后打开开发页面。 | Vite 将 `/api/…` 原样代理到后端。页面与正式版共用同一个取令牌函数、相对 URL 和 SSE 客户端。 |
| 普通浏览器独立开发 | Vite 页面使用本契约的 JSON mock。 | mock 自行提供 bootstrap 和桥适配器，可省略 `native.*` 能力，真机联调使用上一行入口。 |

未设置开发地址时加载 `web/dist/`。源码版相对于入口文件定位资源，打包版相对于随包资源目录定位，均可从其他工作目录启动。打包版始终加载随包静态资源。静态请求校验解析后的文件位于 `dist/` 内，只给 HTML 页面导航提供 SPA 回退。通过认证的未知 API 返回 JSON 404，缺失的静态资源返回 404。

启动器只接受 `http://127.0.0.1:<显式端口>` 形式的开发 origin，拒绝用户信息、路径、查询和片段。Vite 子进程继承 `PICKETT_DEV_ORIGIN`，另由启动器设置 `PICKETT_API_ORIGIN`，值为后端实际 origin。前端的 Vite 配置读取这两个 Node 环境变量，按下表配置。启动器等待自己启动的 Vite，端口被占用时终止本次联调启动。

| Vite 配置 | 约定 |
|---|---|
| `server.host`、`server.port`、`server.strictPort` | `127.0.0.1`、开发 origin 的端口、`true`。 |
| `server.proxy['/api/']` | `target: process.env.PICKETT_API_ORIGIN`、`changeOrigin: true`。转发 `/api/` 下所有接口，保留路径、浏览器的 `Origin`、认证头、并发控制头和 SSE 游标。 |
| 流和跨域 | `server.cors: false`。SSE 逐帧转发，保留响应类型，不缓冲整个响应。HMR 使用 Vite 自己的连接。 |

后端每次启动生成 `secrets.token_urlsafe(32)`。所有 API 都校验 `X-Pickett-Token`，所有入站请求的 `Host` 必须精确匹配 `127.0.0.1:<后端实际端口>`。有 `Origin` 时校验同源，源码联调另接受本次配置的单个开发 origin。代理只改目标 Host，不代填令牌。会话令牌仅存在于后端和受信页面的内存，环境变量只传地址。HTML、`VITE_*`、URL、日志和浏览器存储均不承载令牌。[Vite 代理配置](https://vite.dev/config/server-options#server-proxy) · [Vite 环境变量](https://vite.dev/guide/env-and-mode)

## 桌面桥

前端在 `window.pywebview.api` 就绪后调用 `get_session()`。页面初始化时先检查方法是否存在，否则等待 `window` 的一次 `pywebviewready` 事件。用返回的 `data.token` 设置请求头，向 `data.api_base + '/app/bootstrap'` 请求能力清单。正式版和源码联调均使用此流程。桥只对本次受信顶层页面开放，导航和子框架限制在受信内容内。首页无需模板注入，HTTP 也无需提供领令牌的端点。[pywebview 桥接文档](https://pywebview.flowrl.com/guide/interdomain.html)

所有桥调用返回 Promise，成功值为 `{schema_version:1,data:…}`，业务错误为 `{schema_version:1,error:{code,params}}`。原生选择框被用户取消时返回 `data:null`。

| JS 方法 | 返回的 `data` 与用途 |
|---|---|
| `get_session()` | `{api_base,token}`。页面重载可重新获取本次会话。 |
| `choose_project()` | `{path}`。后端登记所选项目根目录，再由前端调用 `POST /api/project/open`。 |
| `choose_input({workspace_id,kind})` | `{path}`。kind 为 `lin/par/int/var`。在配置中传回该路径。原生层登记所选来源，项目外输入只读同步至项目内工作副本，保留原路径供显示和 v1 草稿关联。 |
| `save_text({suggested_name,text})` | `{saved:true}` 或取消时的 `null`。建议名为单个 .txt 文件名，写入位置由原生保存框决定。 |
| `open_artifact({workspace_id,action,run_id})` | `{opened:true}`。轮次操作 `open_fit/reveal_run_cat/open_run_dir` 必须给 `run_id`。项目操作 `reveal_current_cat/open_project_dir` 传 `run_id:null`。 |

选目录、选输入、保存、打开和定位均走上表的桥方法。涉及项目的调用重新核验工作区、授权目录和解析后的目标，包含 Windows 目录联接。网页只提交已知操作与轮次标识。查看历史详情时可用 `artifacts.fit/cat` 判断原始文件是否存在，项目根的 CAT 由 `current_cat_exists` 表示。

## HTTP、能力与字段

`bootstrap.capabilities` 是**字符串数组**，顺序没有意义。按键是否存在启用入口。它描述接口是否已提供，程序探测、是否已有项目、文件是否存在和草稿能否结构化编辑分别取对应的业务字段。桌面启动器向服务登记可用的桥方法，纯 HTTP 测试服务省略 `native.*`。取会话和取 bootstrap 都先于能力检查。第一阶段桌面版的完整键名如下，表内路由均以 `/api` 开头。

JSON 样例里，`requests` 下每一项可直接作请求体，`responses` 和 `errors` 下每一项是完整 HTTP 响应体，`bridge` 下每一项是桥调用结果，`events` 下每一项是 SSE 帧的 JSON 数据。`responses.workspace` 同时对应打开项目和保存配置，草稿写入与放弃复用对应种类的 `draft_*` 响应结构。

| 能力键 | 方法与路径 | 请求和响应约定 |
|---|---|---|
| 启动时直接调用 | `GET /app/bootstrap` | 见样例 `responses.bootstrap`。 |
| `app.prefs` | `PATCH /app/prefs` | 任选 `lang/theme/geometry/recent_projects`，返回完整偏好。最近列表的编辑不授予目录权限。 |
| `app.updates` | `GET /app/updates` | 检查中返回 202 和 `Retry-After: 1`，其余返回 200。状态为 `checking/available/up_to_date/no_release/unknown/offline/error`。离线带 `error_info`。 |
| `project.open` | `POST /project/open` | `{path}`，返回 Workspace。首次打开使用原生选择授权，已授权的最近项目可直接重开。 |
| `project.config` | `PUT /project/config` | 完整提交 `paths,mode_id,check_qn,nq,publish,note`，返回更新后的 Workspace，保留本次 `workspace_id`。 |
| `draft.read` | `GET /project/draft/{kind}` | kind 为 `par/int/lin`。返回 Draft 和强 `ETag`。三种 `parsed` 结构均有样例。 |
| `draft.write_text`、`draft.discard` | `PUT /project/draft/{kind}`、`DELETE /project/draft/{kind}` | PUT 发 `{text}`，DELETE 无请求体。两者均要求 `If-Match`，成功返回更新后的 Draft 和新版本的 `ETag`。DELETE 恢复源文本，`is_edited=false`。 |
| `project.preflight` | `POST /project/preflight` | 发 `{}`，返回样例中的预检对象。阻塞诊断使 `can_run=false`，重复记录另以 `requires_duplicate_confirmation` 表示。 |
| `runs.list` | `GET /runs` | 返回 `items,publish_state,current_published_run_id,current_cat_exists`。列表只含摘要。 |
| `runs.detail` | `GET /runs/{run_id}` | 返回 `summary,residuals,parameters_raw,parameters,alerts,sources,capacity_info,artifacts`。 |
| `runs.export_text` | `GET /runs/{run_id}/export-text?lang=zh`（或 `en`） | 成功用 `response.text()` 读取完整 v1 报告，类型为 `text/plain; charset=utf-8`。错误仍为 JSON。 |
| `events.stream` | `GET /events` | 带令牌的 `fetch` 流，响应类型为 `text/event-stream`。 |
| `native.choose_project`、`native.choose_input`、`native.save_text`、`native.open_artifact` | 桌面桥的同名方法 | 可用的桌面桥能力在 bootstrap 中逐项公布。 |

第一阶段不公布 `draft.write_ops`、`runs.compare`、`runs.reuse`、`runs.publish`、`runs.meta`、`jobs.run`、`jobs.cancel`。PAR/INT 的 `structured_editable` 仅描述文件格式。结构化写入要同时有 `draft.write_ops`。第二阶段重复确认仍使用 `allow_duplicates:true` 和原 `confirmation_id`。

### 请求头、冲突和流

- 所有 API，包括 bootstrap、文本导出和 SSE，都带 `X-Pickett-Token`。有 JSON 正文时使用 `Content-Type: application/json`。成功 JSON 的业务值在 `data`，失败信息在 `error.code/params`。
- `/project/config`、三种草稿、预检和全部 `/runs` 请求另带 `X-Pickett-Workspace`。应用接口、`project/open` 和会话级 `/events` 只需令牌。前端串行提交 open，只采用最近选择的结果。工作区过期返回 `409 workspace.stale`。
- GET 草稿后原样保存响应头 `ETag`，例如 `"par-demo-1"`（双引号是头值的一部分）。PUT/DELETE 原样带回 `If-Match`。缺头返回 `428 draft.precondition_required`，版本过期返回 `412 draft.changed`。收到 412 时保留编辑器内容，再取最新草稿。无输入且无草稿时 GET 返回 `404 draft.source_missing`。无效令牌返回 `401 auth.invalid_token`，错误 Host 或 Origin 分别返回 `403 auth.invalid_host`、`403 auth.invalid_origin`。
- SSE 首次订阅接收新事件，重连以 `Last-Event-ID` 传最后完整接收的十进制序号。每帧的 `id` 等于 `seq`，`event` 等于 `type`，`data` 是样例 `events` 中的完整 JSON 对象，空行结束一帧。游标过期时在建立流前返回 `409 events.cursor_expired`。恢复时先订阅新流，重取所需快照后处理期间收到的事件，按 `seq` 去重。文件事件按 `project_id` 及本次 `data.workspace_id` 过滤，`data.kind` 为 `lin/current_cat`，`data.change` 为 `created/modified/replaced/deleted`。应用更新事件的 `project_id` 为 `null`。

```text
id: 41
event: file.changed
data: {"schema_version":1,"seq":41,"project_id":"p_demo","type":"file.changed","data":{"workspace_id":"w_demo","kind":"lin","change":"modified"}}

```

### 数据解释

- `lang` 为 `zh/en`，`theme` 为 `system/light/dark`。无构建信息时 `build_info={}`，可用的构建信息含 `source_sha256,git_base,review`。未设几何信息或上次项目时为 `null`。程序探测以 `spfit/spcat` 为键，未找到时为 `{available:false,path:null}`。
- `paths` 固定含 `lin/par/int/var`，未设置为 `null`。`mode_id` 为 `fit_predict/fit_only/predict_only`。`nq` 保留上次选中的 1–6，`check_qn=false` 时跳过检查。`project_id` 标识项目，`workspace_id` 标识本次打开。所有 ID 均为不透明字符串。
- 工作区的 `drafts` 按 `par/int/lin` 列出 `is_edited,revision`。无已知版本可为 `revision:null`，保存时以实际 GET 的响应头为准。Draft 的 `encoding` 使用 v1 解码标识，BOM 和行尾由后端记录。PAR 代码用字符串，字段留原始数值和约束文本，状态为 `fixed/free/linked/unknown`。INT 的逗号或可选字段歧义使 `structured_editable=false`，无法可靠识别的值为 `null`。LIN 仅可改工作副本。预览行号从 1 起算，`line_count` 为全部有效记录数，`preview` 可以是子集。
- 预检以最近一次 `fit_ok` 的归档 LIN 为基准。无基准时 `baseline_run_id,previous_line_count,added,removed` 为 `null`。有基准时增删明细按标准化整行及出现次数计算。`missing_inputs` 使用输入 kind，`missing_programs` 使用程序键。不适用的 `lin/par/int` 段为 `null`。诊断为 `{severity,code,params}`，严重程度为 `info/warning/error`。
- `run_id` 是历史项的键，`seq` 是归档编号。`published` 表示曾经发布，`publish_state` 为 `matched/unmatched/none`。只有匹配到当前文件时才给 `current_published_run_id`。`fit_ok` 独立于整轮 `status_id`，旧状态归一为 `running/done/failed`，无法识别时为 `unknown`。指标缺失为 `null`。历史时间保留归档的 ISO 字符串，旧记录可能没有时区。
- 详情中 `residuals[].raw` 按序保留旧六字段（序号、量子数、观测、计算、差值、不确定度），`unit` 仅在可确定时赋值。`parameters_raw` 保留拟合报告参数段。`parameters` 的行与 PAR 参数 DTO 同形，来自归档拟合参数，可解析时填充。`alerts` 是诊断列表，未分类的原始警告用 `fit.raw_alert` 和 `params.raw`。没有扩容时 `capacity_info=null`。
