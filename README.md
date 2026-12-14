# AI-Interview（智面 / 职启智评）

AI 模拟面试与求职训练系统：上传简历后做结构化解析和岗位匹配，按目标岗位生成多轮追问式面试，
每轮给出带证据的评分，结束后生成报告、学习任务和复盘。

线上地址：用户端 <https://interview.zenithy.art>，管理后台 <https://admin.interview.zenithy.art>。

## 仓库结构

| 目录 | 内容 |
| --- | --- |
| `ai-interview-backend/` | FastAPI + SQLAlchemy（async）+ Alembic + Celery。业务入口在 `app/api/{client,backoffice}`，服务层在 `app/services` |
| `ai-interview-frontend/` | 用户端，Vue 3 + Vite + Pinia |
| `ai-interview-admin/` | 管理后台，Vue 3 + Vite + Pinia |
| `scripts/` | 知识包导入脚本、移动端浏览器检查脚本 |
| `docs/` | 部署说明（`deploy.md`）、ADR、历史文档（`archive/`）、比赛材料（`competition/`） |

后端两个核心服务按主题拆成了 mixin：

- `app/services/client/interview_service.py`：面试编排（开始、作答、流式作答、报告、删除），
  辅助逻辑在 `app/services/client/interview/`（题目计划、公开文本清洗、评估、训练样本、数据集导出等）。
- `app/services/client/ai_service.py`：LLM 运行时（客户端、对话、JSON 修复），
  提示词上下文、简历分析、结构化结果归一化等在 `app/services/client/llm/`。

两个类的方法都是 `classmethod`，互相调用一律走 `cls.xxx`，测试可以直接在类上打补丁。

## 本地开发

后端（Python 3.12）：

```bash
cd ai-interview-backend
python -m venv .venv && . .venv/Scripts/activate   # Linux/macOS: . .venv/bin/activate
pip install -r requirements-test.txt
pytest -q                                          # 不依赖 Postgres / Redis
```

前端与后台（Node 20+）：

```bash
cd ai-interview-frontend && npm install && npm run dev
cd ai-interview-admin && npm install && npm run dev
```

需要完整联调时，`ai-interview-backend/docker-compose.yml` + `docker-compose.dev.yml` 是原有的本地 Postgres / Redis / API 组合（这次重构没有改动它们）。

## 测试与 CI

`.github/workflows/ci.yml` 在每次 push 和 PR 上运行：后端 `pytest`、`ruff` 关键规则（语法错误、未定义名称），
以及用户端和后台的生产构建。

## 部署

生产环境在一台云服务器上用仓库根目录的 `docker-compose.yml` 运行，经共享 Caddy 网关对外提供服务。
步骤、回滚和环境变量见 [docs/deploy.md](docs/deploy.md)，环境变量模板见 [.env.example](.env.example)。

## 历史版本

比赛期间的演示链路（Agent Trace、SFT Preview、OPC 工作流页面和对应脚本）已从主线移除，
完整保留在 tag `competition-final`。
