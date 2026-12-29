import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    DATABASE_URL = os.getenv("DATABASE_URL")
    JWT_SECRET = os.getenv("JWT_SECRET")

    # Gemini
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL")
    GEMINI_EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL")
    # Validade (s) do cache explícito do catálogo BNCC. 0 desliga o cache explícito (o catálogo vai inline).
    BNCC_CACHE_TTL_SECONDS = int(os.getenv("BNCC_CACHE_TTL_SECONDS", "1800"))

    # AWS Cognito
    COGNITO_REGION = os.getenv("COGNITO_REGION", "us-east-1")
    COGNITO_USER_POOL_ID = os.getenv("COGNITO_USER_POOL_ID")
    COGNITO_APP_CLIENT_ID = os.getenv("COGNITO_APP_CLIENT_ID")
    COGNITO_APP_CLIENT_SECRET = os.getenv("COGNITO_APP_CLIENT_SECRET", "")

    # Admin inicial (usado pelo seed_admin.py)
    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
    ADMIN_FULL_NAME = os.getenv("ADMIN_FULL_NAME", "")

    # Tarefas agendadas (resumo automático). Ligadas só no Azure (que define WEBSITE_SITE_NAME), para que um computador
    # de desenvolvimento, que usa o mesmo banco, não as execute. ENABLE_SCHEDULER=true/false força o valor.
    SCHEDULER_ENABLED = os.getenv("ENABLE_SCHEDULER", str(bool(os.getenv("WEBSITE_SITE_NAME")))).strip().lower() == "true"

    FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
    API_URL = os.getenv("API_URL", "http://localhost:8000")

    ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", "")


settings = Settings()
