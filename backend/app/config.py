"""全局配置：路径、服务端口、模型默认参数。运行期可改的配置存在数据库 settings 表。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent          # backend/app
BACKEND_DIR = BASE_DIR.parent                        # backend
CODE_DIR = BACKEND_DIR.parent                        # code
REPO_DIR = CODE_DIR.parent                           # 工作目录

DATA_DIR = Path(os.getenv("QB_DATA_DIR", CODE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = Path(os.getenv("QB_DB_PATH", DATA_DIR / "question_bank.db"))
SEED_PATH = BASE_DIR / "data" / "bank.json"
FRONTEND_DIR = Path(os.getenv("QB_FRONTEND_DIR", CODE_DIR / "frontend" / "dist"))

HOST = os.getenv("QB_HOST", "127.0.0.1")
PORT = int(os.getenv("QB_PORT", "8000"))
SERVE_FRONTEND = os.getenv("QB_SERVE_FRONTEND", "1") == "1"

APP_NAME = "智能刷题系统"
APP_VERSION = "1.3.0"

# 模型默认配置（首次启动写入 settings，之后可在界面修改）
# 默认统一走本地部署的 qwen3.5-4b：解析、讲解、复习规划、出题都无需联网。
DEFAULT_AI = {
    "provider": os.getenv("QB_AI_PROVIDER", "local"),          # local | api | off
    "active_profile_id": os.getenv("QB_ACTIVE_PROFILE", ""),   # 当前默认模型（model_profiles.id）
    "local_base_url": os.getenv("QB_LOCAL_BASE_URL", "http://127.0.0.1:11434"),
    "local_model": os.getenv("QB_LOCAL_MODEL", "qwen3.5-4b"),
    "local_think": os.getenv("QB_LOCAL_THINK", "0"),
    "api_base_url": os.getenv("QB_API_BASE_URL", "https://api.deepseek.com/v1"),
    "api_model": os.getenv("QB_API_MODEL", "deepseek-chat"),
    "api_key": os.getenv("QB_API_KEY", ""),
    "temperature": os.getenv("QB_AI_TEMPERATURE", "0.3"),
    "max_tokens": os.getenv("QB_AI_MAX_TOKENS", "900"),
    "timeout": os.getenv("QB_AI_TIMEOUT", "180"),
    "system_prompt": "",
}

# 参数含义：以上均可用环境变量覆盖，避免改动代码。
