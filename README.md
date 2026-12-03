# 智能刷题系统

面向转正考试备考的刷题应用。题库按知识点组织，可按知识点 / 题型 / 难度 / 题量组卷，答题后给出判分、解析与原文依据；接入大模型提供解析生成、错题讲解、复习规划与仿写出题。

- 前端：Vue 3 + Vite
- 后端：FastAPI + SQLite
- 模型：本地部署或 API 通道，运行期可切换

## 功能

- **练习组卷**：顺序、随机、错题、未做、收藏、薄弱项六种模式，支持快捷键作答，计时可暂停
- **题库检索**：按知识点、题型、难度、核对状态筛选，支持收藏与自定义题目
- **统计分析**：掌握度、正确率、覆盖率、作答趋势、知识点平均用时与错题本
- **智能助手**：题目解析、错题讲解、复习规划、仿写出题，全部流式返回
- **模型管理**：每条配置独立保存地址、模型与密钥，可测试连通性并设为默认

## 快速开始

```bash
cd code
./start.sh          # 生产模式：http://127.0.0.1:8000
./start.sh dev      # 开发模式：后端 8000 + 前端 5173
```

首次运行若 `frontend/dist` 不存在，脚本会自动构建（需要 Node 18+）。

手动启动：

```bash
cd code/backend && pip install -r requirements.txt
python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000

cd code/frontend && npm install && npm run dev
```

## 目录结构

```
code/
├── start.sh              # 一键启动（prod / dev）
├── backend/
│   ├── app/              # main / config / db / schemas
│   │   ├── routers/      # 题库、练习、统计、AI、反馈、管理
│   │   ├── services/     # 判分、统计、模型客户端、提示词
│   │   └── data/         # 题库 json（启动时同步到 SQLite）
│   └── scripts/          # 题库导入、合并、体检、冒烟测试
├── frontend/
│   ├── src/              # api / store / 组件 / 页面
│   └── dist/             # 构建产物（后端直接托管）
└── data/                 # 运行时 SQLite 数据库
```

## 模型配置

在「模型与密钥」页新增配置，每条对应一个通道、一个地址和一个模型：

| 通道 | 说明 |
| --- | --- |
| API 通道 | 远端服务，填写到 `/v1` 为止，系统自动拼接请求路径 |
| 本地部署 | 本地服务；地址以 `/v1` 结尾时按标准补全接口调用，否则按 Ollama 原生协议调用 |
| 关闭 | 只用题库内置解析，其余功能不受影响 |

模型不可用时会自动降级为题库内置解析，并标注降级原因与耗时。设置页的修改持久化到数据库，优先级高于环境变量。

## 常用命令

```bash
cd code
python3 backend/scripts/smoke_test.py     # 接口冒烟测试
python3 backend/scripts/verify_bank.py    # 题库体检
python3 backend/scripts/build_bank.py     # 修改题目后重新合并
```

接口文档：`http://127.0.0.1:8000/docs`

## 环境变量

均可不填，常用项：`QB_PORT`、`QB_HOST`、`QB_DB_PATH`、`QB_SERVE_FRONTEND`、
`QB_AI_PROVIDER`、`QB_LOCAL_BASE_URL`、`QB_LOCAL_MODEL`、`QB_API_BASE_URL`、`QB_API_MODEL`、`QB_API_KEY`。

## 说明

- 题库用于熟悉出题风格与知识点，AI 生成的解析仅供参考，结论以原文依据为准
- 统计口径为每题最近一次作答结果
- SQLite 单机模式，适合个人本地使用；多人并发需替换为 PostgreSQL 并加鉴权
