import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from api import (
    auth_routes, student_routes, diary_routes, pdi_routes,
    school_routes, teacher_routes, case_study_routes,
    chat_routes, prompt_routes, pei_gen_routes,
    municipality_routes, admin_routes, links_routes,
)
from api.auth_routes import router as auth_router
from api.student_routes import router as student_router
from api.diary_routes import router as diary_router
from api import document_routes
from api.document_routes import router as document_router
from api.pdi_routes import router as pdi_router
from api.school_routes import router as school_router
from api.teacher_routes import router as teacher_router
from api.case_study_routes import router as case_study_router
from api.chat_routes import router as chat_router
from api.prompt_routes import router as prompt_router
from api.pei_gen_routes import router as pei_gen_router
from api.municipality_routes import router as municipality_router
from api.admin_routes import router as admin_router
from api import permissions_routes
from api.permissions_routes import router as permissions_router
from api import mcp_access_routes, external_clients_routes
from api.external_clients_routes import router as external_clients_router
from api.mcp_access_routes import router as mcp_access_router
from api import ai_usage_routes
from api.ai_usage_routes import router as ai_usage_router
from api import links_routes
from api.links_routes import router as links_router
from api import family_routes
from api.family_routes import router as family_router
from api import diary_summary_routes
from api.diary_summary_routes import router as diary_summary_router
from api import metrics_routes
from api.metrics_routes import router as metrics_router
from api import skill_routes
from api.skill_routes import router as skill_router
from api import pei_kanban_routes
from api.pei_kanban_routes import router as pei_kanban_router
from api import saved_skill_routes
from api.saved_skill_routes import router as saved_skill_router
from api import diary_question_routes
from api.diary_question_routes import router as diary_question_router
from api import bncc_routes
from api.bncc_routes import router as bncc_router
from api import skill_plan_routes, skill_relation_routes
from api.skill_plan_routes import router as skill_plan_router
from api.skill_relation_routes import router as skill_relation_router
from api import functional_profile_routes
from api.functional_profile_routes import router as functional_profile_router
from api.middleware.audit_middleware import AuditMiddleware
from api.middleware.utc_timestamps import UtcTimestampsMiddleware
from core.config import settings
from core.kernel.container import Container
from infrastructure.services.scheduler import run_forever

container = Container()
container.config.database.url.from_env("DATABASE_URL")
container.wire(modules=[
    auth_routes, student_routes, diary_routes, pdi_routes,
    school_routes, teacher_routes, case_study_routes,
    chat_routes, prompt_routes, pei_gen_routes,
    municipality_routes, admin_routes, ai_usage_routes, links_routes,
    family_routes, diary_summary_routes, metrics_routes, skill_routes,
    pei_kanban_routes, saved_skill_routes, diary_question_routes, bncc_routes,
    functional_profile_routes, skill_plan_routes, permissions_routes, document_routes, skill_relation_routes, mcp_access_routes, external_clients_routes,
])


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = None
    if settings.SCHEDULER_ENABLED:
        task = asyncio.create_task(run_forever(lambda: container.run_auto_summaries_use_case().execute()))
    yield
    if task:
        task.cancel()


app = FastAPI(
    lifespan=lifespan,
    title="Agente IA TEA",
    version="1.0.0",
    description="API para o Mestrado",
)

app.state.container = container  # usado por api.student_access.guard_record

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# datas saem da API marcadas como UTC, para o navegador converter ao fuso de quem acessa
app.add_middleware(UtcTimestampsMiddleware)

# Audit middleware runs after CORS
app.add_middleware(AuditMiddleware, database=container.database())

app.container = container
app.include_router(auth_router)
app.include_router(student_router)
app.include_router(diary_router)
app.include_router(document_router)
app.include_router(pdi_router)
app.include_router(school_router)
app.include_router(teacher_router)
app.include_router(case_study_router)
app.include_router(chat_router)
app.include_router(prompt_router)
app.include_router(pei_gen_router)
app.include_router(municipality_router)
app.include_router(admin_router)
app.include_router(permissions_router)
app.include_router(mcp_access_router)
app.include_router(external_clients_router)
app.include_router(ai_usage_router)
app.include_router(links_router)
app.include_router(family_router)
app.include_router(diary_summary_router)
app.include_router(metrics_router)
app.include_router(skill_router)
app.include_router(pei_kanban_router)
app.include_router(saved_skill_router)
app.include_router(diary_question_router)
app.include_router(bncc_router)
app.include_router(skill_plan_router)
app.include_router(skill_relation_router)
app.include_router(functional_profile_router)


@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "ok", "message": "TEA AI Agent API is running"}
