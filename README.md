# AI课程学习助手与学习路径推荐系统

《软件系统设计与应用S》课程设计。我们把课程资料集中到系统里：学生可以问 AI、看学习情况、生成学习顺序；老师上传资料，管理员审核。

小组成员：潘洋熙 2025120382、杨宪超 2026120529、黄杰 2025120362

## 主要功能

- 学生：注册登录；按课程向 AI 提问，回答带引用来源；按章节查看知识点状态并做章节测试；生成学习路径和整章教学 HTML；浏览、搜索、下载、收藏资料。
- 教师：一次上传多个文件，系统自动判断课程、章节、分类和知识点并审批；查看上传记录和每个学生各课程的学习情况。
- 管理员：查看和删除资源、重新审批没通过的资源；配置 AI 和 Tavily；启停账号；查看调用日志。

## 技术栈

- 后端：FastAPI、SQLAlchemy 2.0、Pydantic、JWT
- 前端：Vue 3、Vite、Vue Router、Axios
- 数据库与检索：便携版使用 SQLite + 本地关键词检索，正式版使用 MySQL + Chroma
- AI：OpenAI 兼容的 Chat Completions 接口（默认 Mock 模式，可离线运行），可选 Tavily 网络搜索

## 本地运行

后端默认使用 SQLite，不配置密钥也可以运行，首次启动会自动写入演示数据。

```bash
cd 后端   # GitHub 仓库里目录名是 backend
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

接口文档：http://localhost:8000/docs

前端：

```bash
cd 前端   # GitHub 仓库里目录名是 frontend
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
cd 后端   # GitHub 仓库里目录名是 backend
python -m pytest
```

## 环境变量

可以复制 `.env.example` 为 `.env` 后修改，常用配置：

- `DATABASE_URL`：数据库连接，默认 `sqlite:///./app.db`
- `LLM_ENABLED`、`LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`：大模型配置
- `WEB_SEARCH_ENABLED`、`TAVILY_API_KEY`：Tavily 网络搜索配置
- `USE_CHROMA`、`CHROMA_HOST`、`CHROMA_PORT`：Chroma 配置

管理员也可以在“管理端 → AI 配置”里改模型和搜索配置。

## 目录结构

```text
后端/
  app/
    api/        接口路由
    core/       配置、数据库、认证与初始化
    providers/  大模型 Provider 适配
    services/   问答、Agent、检索、路径推荐、章节测试、资源、审批与处理、文档处理、上传分类、调用日志
  scripts/      课程资料导入脚本
  tests/        pytest 测试
前端/
  src/
    api/        请求封装
    router/     路由
    views/      登录、问答、学习画像与推荐路径、资料库、收藏夹、教师端、学生学习情况、管理端
docker-compose.yml
```

> 提交包里的目录叫 `后端` / `前端`，GitHub 仓库里对应 `backend` / `frontend`，代码内容是一样的。

## 部署

```bash
cp .env.example .env
# 按需填写 LLM_API_KEY、TAVILY_API_KEY 等
docker compose up -d --build
```

前端地址 http://localhost:8080，后端健康检查 http://localhost:8000/health。

> 正式版发布包里带 `启动.bat`（脚本在 `deploy/windows/`），双击后会检查环境；没装 Docker 时会提示并帮你下载安装，装好后自动构建、启动并打开页面。Docker Compose 配置已经写好，平时演示主要用便携版。
