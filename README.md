# AI课程学习助手与学习路径推荐系统

《软件系统设计与应用S》课程设计项目。系统围绕课程资料库提供对话式问答、学习路径推荐和课程资源管理，分为学生、教师、管理员三种角色。

小组成员：潘洋熙 2025120382、杨宪超 2026120529、黄杰 2025120362

## 主要功能

- 学生端：注册登录、对话式问答（优先检索所选课程资料，未命中时扩大检索其他课程或联网搜索，支持流式输出和参考资料）、学习画像与推荐路径分页（学习画像紧凑展示，未测试默认未掌握，通过章节测试由路径推荐 Agent 评阅后自动更新状态；选择章节生成后跳转到推荐学习路径页查看路线图、分阶段计划和建议；章节可生成本章教学HTML，测试后可下载批改报告）、资料库浏览/搜索/按课件、课本、习题分类及按章节/期中/期末/全课程整本范围筛选/收藏/下载与收藏夹
- 教师端：顶部导航分为“资料上传”和“学生学习情况”；资料上传支持点击或拖拽一次上传多个文件（PDF、PPTX、DOCX、TXT、MD），由审批与处理 Agent 自动判断课程、章节、范围、分类和知识点，必要时自动新建课程/章节/知识点，并可查看上传记录和资源统计；学生学习情况按学生和课程查看掌握进度、平均掌握度和最近测试成绩
- 管理端：按课程/章节及期中/期末/全课程整本资料审核、使用审批与处理 Agent 提取正文并审批、删除资源，通过修改/保存模式配置 AI 与 Tavily，管理用户账号状态，查看标注来源用户和 Agent 的调用日志
- 审批与处理 Agent：对上传文件按文件名和内容自动判断课程、章节、范围（按章节/期中/期末/全课程整本）、分类（课件/课本/习题）和知识点，必要时创建课程/章节/知识点；提取清洗 PDF/PPTX/DOCX 正文，审核通过后切片写入课程 RAG 知识库，供问答和路径推荐 Agent 使用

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
    services/   问答、Agent、检索、路径推荐、章节测试、资源、审批与处理、文档处理、上传分类、调用日志
  scripts/      课程资料导入脚本
  tests/        pytest 测试
frontend/
  src/
    api/        请求封装
    router/     路由
    views/      登录、问答、学习画像与推荐路径、资料库、收藏夹、教师端、学生学习情况、管理端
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
