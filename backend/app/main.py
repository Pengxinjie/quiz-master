"""FastAPI 应用入口。

启动：python -m backend.app.main  或  uvicorn app.main:app --port 8000
可选：QB_SERVE_FRONTEND=1 时同时托管前端静态资源（单端口部署）。
"""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, db
from .routers import admin, ai, exams, feedback, meta, practice, questions, stats
from .services import llm as llm_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("qb")


@asynccontextmanager
async def lifespan(app: FastAPI):
    counts = db.init_db()
    log.info("题库同步完成：%s 题 / %s 个知识点", counts["questions"], counts["knowledge_points"])
    log.info("数据库：%s", config.DB_PATH)

    # 后台预热本地模型，首个提问不用等加载
    async def _warm() -> None:
        cfg = llm_service.load_config()
        if cfg.provider == "local":
            ok = await llm_service.warmup(cfg)
            log.info("本地模型预热：%s（%s）", "完成" if ok else "跳过/失败", cfg.model)

    warm_task = asyncio.create_task(_warm())
    yield
    warm_task.cancel()


app = FastAPI(title=config.APP_NAME, version=config.APP_VERSION, lifespan=lifespan,
              description="转正考试智能刷题系统 API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (meta.router, exams.router, questions.router, practice.router, stats.router, ai.router,
          feedback.router, admin.router):
    app.include_router(r)


@app.get("/api")
def api_root():
    return {"name": config.APP_NAME, "version": config.APP_VERSION, "docs": "/docs"}


if config.SERVE_FRONTEND and config.FRONTEND_DIR.exists():
    assets = config.FRONTEND_DIR / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/")
    def index():
        return FileResponse(str(config.FRONTEND_DIR / "index.html"))

    @app.get("/{path:path}")
    def spa(path: str):
        target = config.FRONTEND_DIR / path
        if target.is_file():
            return FileResponse(str(target))
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return FileResponse(str(config.FRONTEND_DIR / "index.html"))


def run() -> None:
    import uvicorn

    uvicorn.run("app.main:app", host=config.HOST, port=config.PORT, reload=False)


if __name__ == "__main__":
    run()
