# 智能刷题系统（前后端分离）

面向转正考试备考的智能刷题系统：题库按知识点组织，支持按**知识点 / 题型 / 难度 / 题量**组卷，
答题后给出判分、解析与**原文依据**，并接入大模型提供解析生成、错题讲解、复习规划与仿写出题。

- 前端：Vue 3 + Vue Router + Vite（macOS 风格，深浅色双主题，流式打字效果）
- 后端：FastAPI + SQLite（仅标准库 sqlite3，无 ORM / 无外部服务依赖）
- 模型：本地 Ollama（qwen3.5-4b，可开关**深度思考**）+ 任意 OpenAI 兼容 API，运行期可切换

---

## 1. 快速开始

### 一键启动（推荐）

```bash
cd code
./start.sh                # 生产模式：http://127.0.0.1:8000 （后端同时托管前端）
./start.sh dev            # 开发模式：后端 8000 + 前端 5173（热更新）
```

首次运行若 `frontend/dist` 不存在，脚本会自动 `npm install && npm run build`（需要 Node 18+）。

### 手动启动

```bash
# 后端
cd code/backend
pip install -r requirements.txt
python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 前端（开发模式，需 Node）
cd code/frontend
npm install
npm run dev        # http://127.0.0.1:5173，/api 自动代理到 8000
```

### 启用模型

前端「设置」页可直接配置，也可以提前拉起本地模型：

```bash
ollama serve                     # 若未常驻
ollama pull qwen3.5-4b           # 已有则跳过
```

设置页可选择：

| 通道 | 说明 | 默认值 |
| --- | --- | --- |
| 本地 Ollama | 无需联网，`/api/chat` 流式 | `http://127.0.0.1:11434`，模型 `qwen3.5-4b` |
| API 通道 | 任意 OpenAI 兼容 `/chat/completions`（DeepSeek、通义、Moonshot、vLLM、LM Studio…） | `https://api.deepseek.com/v1`，`deepseek-chat` |
| 关闭 | 只用题库内置解析，其余功能不受影响 | — |

**深度思考（thinking）**：在模型配置里保存默认值，聊天/讲解的输入框上也可临时切换。

- 关闭（默认）：直接作答，**首字 0.05–0.6 s，整段 4–6 s**；
- 开启：先输出推理过程再给答案，预算 `QB_LOCAL_THINK_TOKENS`（默认 1024）；
- ⚠️ `qwen3.5-4b` 的 thinking 实测会一路输出英文「Thinking Process」直到耗尽预算、正文永远为空，
  因此该模型在本地通道**不提供思考开关**（后端 `supports_think()` 直接返回 false，前端置灰）；
- 其他支持推理的模型（API 通道的 reasoner 类）不受影响；
- 若正文仍为空，后端会自动改用快速模式**流式补答**，不会让界面空等。

**本地推理提速**（`services/llm.py`）：

| 手段 | 效果 |
|---|---|
| `keep_alive=30m` | 模型常驻，避免空闲 5 分钟后卸载、下次提问重新加载 3.4 GB（省 5–15 s） |
| 启动预热 | 应用启动即发一条 1-token 请求把权重加载进显存，首个提问不用等 |
| `num_ctx=4096` | 题库提示词最长约 1.5k token，无需 8k 上下文（省显存、略提 prefill） |
| `num_predict` 限幅 | 正文 ≤1200 token；思考模式 ≤`QB_LOCAL_THINK_TOKENS`（原实现放开到 6144，一次能跑 3 分钟） |
| 对话历史裁剪 | 只带最近 6 条、每条截断 800 字（原来 12 条 × 2000 字，prefill 翻倍） |

实测（M 系列 Mac / qwen3.5-4b Q4_K_M / 31 tok·s⁻¹）：题干解析 3.7–4.2 s、自由问答 5.6 s、错题讲解 3.7 s，
首字 0.05–0.6 s。

---

## 2. 目录结构

```
code/
├── start.sh                      # 一键启动（prod / dev）
├── backend/
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py               # FastAPI 入口（CORS、路由注册、静态托管）
│   │   ├── config.py             # 路径/端口/模型默认值（全部可用环境变量覆盖）
│   │   ├── db.py                 # SQLite 建表与题库同步（幂等 upsert）
│   │   ├── schemas.py            # Pydantic 请求/响应模型
│   │   ├── routers/
│   │   │   ├── meta.py           # /api/meta /api/health
│   │   │   ├── questions.py      # 题库检索、详情、收藏
│   │   │   ├── practice.py       # 组卷、会话、提交判分
│   │   │   ├── stats.py          # 总览、知识点掌握度、错题
│   │   │   ├── ai.py             # 模型配置/密钥管理 + 4 个 SSE 生成接口
│   │   │   ├── feedback.py       # 题目反馈（题干/选项/答案/解析）
│   │   │   └── admin.py          # Excel/CSV 导入、手动增删题
│   │   ├── services/
│   │   │   ├── grading.py        # 答案归一化与判分（完全不泄题）
│   │   │   ├── analytics.py      # 统计口径与智能组卷 SQL
│   │   │   ├── llm.py            # 双通道模型客户端（流式 + 非流式）
│   │   │   └── prompts.py        # 提示词模板（解析/错题/推荐/仿写）
│   │   └── data/
│   │       ├── bank.json             # 合并后的题库（运行时同步到 SQLite）
│   │       ├── questions_docs.json   # 主题库：考试资料整理（86 题）
│   │       ├── questions_sample.json # 风格参考库（65 题，由 xlsx 生成）
│   │       ├── questions_extra.json  # 扩写库（249 题，AI 依据原文生成）
│   │       ├── source_qa.json        # 从 docx 抽出的出题素材（162 条）
│   │       └── sample_curation.json  # 示例题的知识点/解析/核对标注
│   └── scripts/
│       ├── import_excel.py       # 题库/学习资料.xlsx → questions_sample.json
│       ├── extract_source_qa.py  # 考试资料/*.docx → source_qa.json（出题素材）
│       ├── generate_questions.py # 素材 → questions_extra.json（按知识点/题型补题）
│       ├── build_bank.py         # 合并题库 + 结构校验
│       ├── verify_bank.py        # 题库体检（答案/选项/来源可追溯性）
│       └── smoke_test.py         # 19 项接口冒烟测试
├── frontend/
│   ├── src/
│   │   ├── api.js                # fetch 封装 + SSE 流式解析
│   │   ├── store.js              # reactive 全局状态（元数据/统计/会话/主题）
│   │   ├── style.css             # macOS 风格设计系统（浅/深色）
│   │   ├── components/           # Icon / SideBar / MarkdownView / ModelPicker / AiExplain / QuestionFeedback
│   │   └── views/                # 概览 / 练习 / 题库 / 错题本 / 助手 / 模型与密钥 / 设置
│   └── vite.config.js            # /api 代理到 8000
└── data/                         # 运行时生成：question_bank.db
```

---

## 3. 题库与可追溯性

题库共 **400 题**（单选 138 / 多选 134 / 判断 128），15 个知识点**每个都同时覆盖三种题型**。
分三类来源：

| 来源 | 题量 | 说明 |
| --- | --- | --- |
| `docs`（主题库） | 86 | 依据 `考试资料/` 下 7 份培训材料整理（网络、政企、市场服务、企业文化、法律合规、廉洁从业、公文保密） |
| `sample`（风格参考） | 65 | 取自 `题库/学习资料.xlsx`，仅作出题风格与题型配比参考 |
| `docs`（扩写） | 249 | 用「考试资料 + 题库既有题」作素材，由 API 模型批量扩写，逐题带原文引文 |

每道题在 `source` 中记录：**来源文件、页码/小节定位、原文引文**；在 `verify` 中记录**核对状态**：

| 状态 | 含义 |
| --- | --- |
| `verified`（111 题） | 答案可在资料原文中直接验证（引文即依据） |
| `keyed`（34 题） | 依题库口径保留，资料未直接给出，已标注待复核 |
| `ai`（249 题） | AI 依据原文扩写，已通过结构校验与「引文必须逐字出现在素材中」的校验，待人工复核 |
| `corrected`（3 题） | 已按题意修正答案，**保留原始答案**便于还原 |
| `flagged`（3 题） | 题干/选项存在录入瑕疵（笔误、选项重复），答案保留并标注说明 |

已校正的 3 题：

| ID | 题干 | 原答案 | 现答案 | 依据 |
| --- | --- | --- | --- | --- |
| S008 | 大模型在以下哪种任务中表现出显著优势 | B 低参数任务 | C 多模态任务 | 与「大模型＝泛化/多模态」定义矛盾 |
| S021 | “九天”是中国移动旗下的云计算品牌 | 正确 | 错误 | 九天＝AI 大模型基座；移动云＝云计算品牌 |
| S049 | FTTR 网络适合以下哪种场景 | A 大型工厂 | C 普通家庭 | FTTR 定位「光纤到房间、全屋 Wi-Fi」 |

校验与构建：

```bash
cd code
python3 backend/scripts/verify_bank.py    # 题库体检（结构 + 来源可追溯性）
python3 backend/scripts/build_bank.py     # 修改题目后重新合并
python3 backend/scripts/import_excel.py   # 从 xlsx 重新生成示例库
python3 backend/scripts/smoke_test.py     # 19 项接口自测
```

### 扩充题库（可重复执行）

```bash
# 1) 把 考试资料/*.docx 抽成结构化素材（问答条目 + 小节整段，超长自动切块）
python3 backend/scripts/extract_source_qa.py

# 2) 按「每知识点 × 每题型 ≥ 8 道」的缺口调用模型扩写，结果写入 questions_extra.json
python3 backend/scripts/generate_questions.py --dry-run   # 先看计划
python3 backend/scripts/generate_questions.py             # 实际生成（默认 8 并发）

# 3) 合并 + 体检
python3 backend/scripts/build_bank.py && python3 backend/scripts/verify_bank.py
```

扩写流水线的几个约束（`generate_questions.py`）：

- 素材按知识点关键词打分归类；某知识点素材不足时，用题库里同知识点的既有题当素材，
  保证「安全生产」「沟通表达」这类资料较少的模块也能出题；
- 每道题都要求模型给出 `quote`，**校验时必须能在素材中逐字找到**，否则丢弃；
- 单选必须 1 个正确项、多选 2~3 个、判断统一转成 `T/F` 选项；
- 生成后按题干相似度（≥0.86）与全库去重，避免同一事实反复出现。

> 说明：题库不是本次考试原题，仅用于熟悉出题风格与知识点；AI 生成的解析仅供参考，结论以「原文依据」为准。

---

## 4. 接口一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 服务与模型连通性 |
| GET | `/api/meta` | 知识点（含题量）、题型、来源统计 |
| GET | `/api/questions` | 检索：`kp`、`type`、`difficulty`、`search`、`status`、`origin`、分页、`with_answer` |
| GET | `/api/questions/{id}` | 题目详情，`reveal=0` 时不返回答案（练习态） |
| POST/DELETE | `/api/questions/{id}/bookmark` | 收藏 / 取消收藏 |
| POST | `/api/sessions` | 组卷：`mode`、`limit`、`types`、`kp`、`difficulty` |
| GET | `/api/sessions/{id}` | 会话进度与作答情况 |
| POST | `/api/attempts` | 提交作答 → 判分、答案、解析、原文依据 |
| GET | `/api/stats/overview` | 总览（覆盖率、正确率、趋势、错题数） |
| GET | `/api/stats/knowledge` | 15 个知识点掌握度与薄弱项 |
| GET | `/api/stats/wrong` | 错题本（最近一次作错） |
| GET/PUT | `/api/ai/config` | 模型通道与参数（Key 打码返回） |
| GET | `/api/ai/models` | 可选模型清单（API 通道只列已保存的配置；本地额外列本机模型） |
| GET/POST | `/api/ai/profiles` | 模型配置（名称 / 通道 / 地址 / 模型 / 密钥）列表与新增 |
| PUT/DELETE | `/api/ai/profiles/{id}` | 编辑、删除模型配置 |
| POST | `/api/ai/profiles/{id}/activate` | 设为默认模型 |
| POST | `/api/ai/profiles/{id}/test` | 用该条配置探测连通性 |
| GET/POST | `/api/feedback` | 题目反馈列表与提交 |
| PATCH/DELETE | `/api/feedback/{id}` | 标记已处理 / 重新打开、删除 |
| POST | `/api/ai/test` | 连通性探测 + 可用模型列表 |
| POST | `/api/ai/explain` | **SSE** 解析生成：`mode=explain/hint/wrong/extend` |
| POST | `/api/ai/chat` | **SSE** 多轮问答（可带题目上下文） |
| POST | `/api/ai/recommend` | **SSE** 基于掌握度的复习规划 |
| POST | `/api/ai/generate` | **SSE** 仿照题库风格出新题（`kp`、`count`） |
| POST | `/api/import` | 导入 xlsx/csv（请求体为文件二进制，`?filename=`） |
| POST | `/api/questions` | 手动新增题目 |
| DELETE | `/api/questions/{id}` | 删除自定义题目（`origin=custom`） |

交互式文档：`http://127.0.0.1:8000/docs`

**所有调用大模型的接口一律流式**：`explain / chat / recommend / generate` 都返回 `text/event-stream`，
后端只保留 `llm.astream()` 一条生成路径（同步补全已移除），前端统一走 `streamAI()` 增量渲染，
包含思考、降级、补答在内的每一段内容都是边生成边推送，不存在「等全部生成完再显示」的接口。

SSE 事件格式（前端按 `type` 分发）：

```text
data: {"type":"start","kind":"chat","provider":"local","model":"qwen3.5-4b","think":false,
       "started_at":"2026-12-01 11:20:02","think_supported":true}
data: {"type":"reasoning","text":"..."}   # 仅思考模式
data: {"type":"content","text":"..."}
data: {"type":"notice","text":"已自动切换快速模式补答…"}
data: {"type":"fallback","text":"题库内置解析…"}   # 模型不可用时降级
data: {"type":"done","provider":"local","model":"qwen3.5-4b","think":false,
       "started_at":"2026-12-01 11:20:02","finished_at":"2026-12-01 11:20:06",
       "latency_ms":4213,"fallback":false,"error":""}
```

`chat` / `recommend` / `explain` / `generate` 都接受可选的 `provider` / `model` / `think` / `temperature`
四个覆盖字段，只影响本次请求，不写回全局设置——智能助手的模型下拉框就是靠它实现的。

---

## 5. 关键设计

**判分不泄题**：练习时 `GET /api/questions/{id}?reveal=0` 只返回题干与选项；答案、解析、原文依据在
`POST /api/attempts` 判分后返回，前端再合并进缓存。

**判分口径**：单选/判断完全一致；多选必须完全命中（不设漏选得分）；判断题同时兼容 `正确/错误`、
`T/F`、`对/错` 等写法。

**降级策略**：模型未启动、超时或返回为空时，AI 面板自动展示题库内置解析 + 原文依据，并提示原因，
界面不会空转。

**思考模式**：`think` 参数透传到 Ollama；流式输出把 `message.thinking` 与 `message.content` 分开推送，
前端折叠展示推理过程。智能助手的输入框里可就地切换「深度思考 / 快速模式」，只对当前会话生效。

**回答可追溯**：每条 AI 回答都带 `模型名 + 通道 + 生成时间 + 耗时`，降级时标签变成「题库内置解析」，
调用失败时变成红色「调用失败」，避免把兜底文案误认成模型输出。

**模型与密钥管理**：`model_profiles` 表是模型清单的唯一来源，每条 = 一个通道 + 地址 + 模型 + 独立 API Key。
下拉框只显示这里保存的条目（一个 Key 不会带出一串服务商模型）；本地 Ollama 额外列出本机已安装的模型，
选中即可用、不必保存。旧版单通道配置在首次启动时自动迁移成默认条目。

**题目反馈**：练习页每题解析下方可提交反馈（题干 / 选项 / 答案 / 解析 + 文字说明 + 当时的作答），
写入 `question_feedback` 表，在「设置 · 题目反馈」里汇总与标记处理，便于批量修正题库和解析。

**Markdown 渲染**：`frontend/src/markdown.js` 是零依赖的轻量渲染器（先转义再做结构，防 XSS，链接仅放行
`http(s)/mailto/#/相对路径`），支持标题、列表（可嵌套、允许列表项间空行）、表格、代码块、引用与分割线，
并对流式未闭合的围栏做兜底，打字过程中不会吞内容。

**会话恢复**：练习进度写入 `localStorage`，刷新页面可继续；从概览点击「练该知识点」时以新参数为准。

**数据同步**：启动时按 `bank.json` 幂等 upsert 题库，作答记录、收藏、会话不受影响；导入的自定义题目
（`origin=custom`）不会被覆盖。

---

## 6. 环境变量（均可选）

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `QB_PORT` / `QB_HOST` | `8000` / `127.0.0.1` | 后端监听 |
| `QB_SERVE_FRONTEND` | `1` | 是否由后端托管 `frontend/dist` |
| `QB_DB_PATH` | `code/data/question_bank.db` | SQLite 路径 |
| `QB_AI_PROVIDER` | `local` | 首次启动的默认通道 |
| `QB_LOCAL_BASE_URL` / `QB_LOCAL_MODEL` | `http://127.0.0.1:11434` / `qwen3.5-4b` | 本地模型 |
| `QB_LOCAL_THINK` | `0` | 默认是否开启深度思考 |
| `QB_LOCAL_NUM_CTX` | `4096` | 本地模型上下文长度，调小更快更省显存 |
| `QB_LOCAL_KEEP_ALIVE` | `30m` | 模型常驻时长，避免反复加载 |
| `QB_LOCAL_THINK_TOKENS` | `1024` | 思考模式的输出预算上限 |
| `QB_API_BASE_URL` / `QB_API_MODEL` / `QB_API_KEY` | DeepSeek 默认值 | API 通道 |
| `QB_AI_TEMPERATURE` / `QB_AI_MAX_TOKENS` / `QB_AI_TIMEOUT` | `0.3` / `900` / `180` | 生成参数 |

设置页的修改会持久化到数据库 `settings` 表，优先级高于环境变量。

---

## 7. 常见问题

**端口被占用**：`lsof -i :8000` 找到进程后 `kill`，或 `QB_PORT=8010 ./start.sh`。

**AI 报「无法连接模型服务」**：确认 `ollama list` 里有 `qwen3.5-4b`；用设置页「测试连接」查看可用模型
列表与地址是否正确。

**本地模型很慢**：先看下拉框里思考开关是否可点——`qwen3.5-4b` 已禁用思考模式；其次确认有没有频繁冷启动
（`curl 127.0.0.1:11434/api/ps` 看 `expires_at` 是否接近当前时间，可用 `QB_LOCAL_KEEP_ALIVE=2h` 延长）。
仍慢的话把 `QB_LOCAL_NUM_CTX` 调到 `2048`、`QB_AI_MAX_TOKENS` 调到 `500`。

**导入失败**：表头需含 `题干 / 题型 / 选项 / 答案`（`解析`、`知识点` 可选）；题型写 `单选`、`多选`、`判断`，
多选答案写 `ABD`，判断题答案写 `正确/错误`。

---

## 8. 已知限制

- 249 道扩写题由模型依据原文生成，已通过结构与「引文逐字可查」校验，但**语义正确性仍需人工复核**：
  在题库页把「核对状态」筛成 `AI 扩写·待核对`，逐题确认后即可在导入流程中把 `verify.status` 改为 `verified`；
- 65 道示例题沿用原题库答案口径，其中 34 题标注为 `keyed`（培训资料未直接覆盖），建议结合课件复核；
- 统计口径为「每题最近一次作答结果」，不保留多次作答的加权掌握度；
- SQLite 单机模式，适合个人/小团队本地部署；如需多人并发请替换为 PostgreSQL 并加鉴权；
- 题库导入按表头匹配列，暂不支持单元格富文本与图片题干。
