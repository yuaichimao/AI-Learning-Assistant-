# AI课程学习助手与学习路径推荐系统

《软件系统设计与应用S》课程设计项目。系统围绕课程资料库提供对话式问答、学习路径推荐和课程资源管理，分为学生、教师、管理员三种角色。

小组成员：潘洋熙 2025120382、杨宪超 2026120529、黄杰 2025120362

## 主要功能

- 学生端：注册登录、对话式问答（优先检索所选课程资料，未命中时扩大检索其他课程或联网搜索，支持流式输出和参考资料）、学习路径推荐（按章节维护未掌握/不熟练/熟练状态，选择章节后由路径推荐 Agent 生成路线图、分阶段学习计划和建议；章节可生成教学HTML、开始本章测试并下载 Agent 批改报告，评阅后自动更新知识点掌握状态）、资料库浏览/搜索/按课件、课本、习题分类及按章节/期中/期末/全课程整本范围筛选/收藏/下载与收藏夹
- 教师端：点击或拖拽一次上传多个课程资源（PDF、PPT/PPTX、DOCX、TXT、MD），课程、章节、范围、课件/课本/习题分类和知识点由审批与处理 Agent 自动判断，必要时自动新建课程、章节和知识点、查看上传记录和学情统计；上传记录显示“审批与处理中 / 已通过 / 未通过并附理由”
- 管理端：按课程和章节审核、使用审批与处理 Agent 提取正文并审批、删除资源，修改 AI 与 Tavily 配置、管理用户账号状态、查看调用日志
- 审批与处理 Agent：把教师上传的 PDF、PPT/PPTX、DOCX 提取并清洗为可读正文，审核通过后切片写入课程 RAG 知识库，供问答和路径推荐 Agent 使用

## 技术栈

- 后端：FastAPI、SQLAlchemy 2.0、Pydantic、JWT
- 前端：Vue 3、Vite、Vue Router、Axios
- 数据库与检索：演示使用 SQLite + 本地关键词检索，正式部署配置 MySQL + Chroma
- AI：OpenAI 兼容的 Chat Completions 接口（默认 Mock 模式，可离线运行），可选 Tavily 网络搜索

## 本地运行

后端默认使用 SQLite，不配置密钥也可以运行，首次启动会自动写入演示数据。

```bash
cd backend
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

接口文档：http://localhost:8000/docs

前端：

```bash
cd frontend
npm install
npm run dev
```

打开 http://localhost:5173

演示账号：

| 角色 | 用户名 | 密码 |
| --- | --- | --- |
| 学生 | student | student123 |
| 教师 | teacher | teacher123 |
| 管理员 | admin | admin123 |

## 运行测试

```bash
cd backend
python -m pytest
```

## 环境变量

可复制 `.env.example` 为 `.env` 后修改。常用配置：

- `DATABASE_URL`：数据库连接，默认 `sqlite:///./app.db`
- `LLM_ENABLED`、`LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`：大模型配置
- `WEB_SEARCH_ENABLED`、`TAVILY_API_KEY`：Tavily 网络搜索配置
- `USE_CHROMA`、`CHROMA_HOST`、`CHROMA_PORT`：Chroma 配置

管理员也可以在管理端“AI 配置”中修改上述模型和搜索配置。

## 目录结构

```text
backend/
  app/
    api/        接口路由
    core/       配置、数据库、认证与初始化
    providers/  大模型 Provider 适配
    services/   问答、Agent、检索、路径推荐、资源、审批与处理、文档处理
  scripts/      课程资料导入脚本
  tests/        pytest 测试
frontend/
  src/
    api/        请求封装
    router/     路由
    views/      登录、问答、学习路径、资料库、教师端、管理端
docker-compose.yml
```

## 部署

```bash
cp .env.example .env
# 按需填写 LLM_API_KEY、TAVILY_API_KEY 等
docker compose up -d --build
```

前端地址 http://localhost:8080，后端健康检查 http://localhost:8000/health。

> 正式版发布包内提供 `启动.bat`（脚本源码在 `deploy/windows/`），双击可检测并引导安装 Docker Desktop，自动执行 `docker compose up -d --build` 并打开页面。Docker Compose 配置已准备好，本地演示主要使用 SQLite 便携方式运行。
