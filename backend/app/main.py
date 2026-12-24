import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import admin, auth, courses, favorites, qa, recommend, resources, statistics
from app.core.bootstrap import init_db, start_auto_review_watcher
from app.core.errors import AppError
from app.core.config import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    start_auto_review_watcher()
    yield


app = FastAPI(title="AI课程学习助手与学习路径推荐系统", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:8080"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse(status_code=exc.status_code,
                        content={"code": exc.code, "message": exc.message, "data": None})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400,
                        content={"code": 400, "message": "参数缺失或格式错误", "data": None})


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(status_code=exc.status_code,
                        content={"code": exc.status_code, "message": str(exc.detail), "data": None})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    return JSONResponse(status_code=500,
                        content={"code": 500, "message": "系统内部错误", "data": None})


@app.get("/health")
def health():
    return {"status": "ok", "app": get_settings().app_name}


for module in (auth, courses, qa, recommend, resources, admin, statistics, favorites):
    app.include_router(module.router)

_DIST = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist"))
if os.path.isdir(_DIST):
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="web")
