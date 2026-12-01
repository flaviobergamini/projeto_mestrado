"""Vínculos professor-aluno e visão de relações. Camada HTTP apenas: a regra fica nos use cases."""
from fastapi import APIRouter, Depends, Query, HTTPException, status
from pydantic import BaseModel
from typing import Optional
from dependency_injector.wiring import inject, Provide

from api.dependencies import get_current_user, require_roles, require_write
from api.student_access import accessible_among, ensure_student_access, student_scope_condition
from infrastructure.database_context.database import Database
from core.use_case.links.parent_links_use_cases import ParentLinksUseCases
from core.kernel.container import Container
from core.kernel.result import Result
from core.use_case.links.links_use_cases import (
    ListStudentsWithLinksUseCase, ListLinkableTeachersUseCase, SetStudentTeachersUseCase,
    SetTeacherStudentsUseCase, GetRelationsUseCase, ListStudentResponsiblesUseCase,
)

router = APIRouter(prefix="/links", tags=["Links"])

WRITERS = ("admin", "coordenacao")


class SetTeachersBody(BaseModel):
    teacher_ids: list[str]


class SetStudentsBody(BaseModel):
    student_ids: list[str]


class SetParentsBody(BaseModel):
    parent_ids: list[str]


def _unwrap(result: Result):
    if result.is_ok:
        return result.value
    if result.is_not_found:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=result.not_found_error)
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.bad_request_error or result.error)


@router.get("/students")
@inject
async def list_students_with_links(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    name: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
    use_case: ListStudentsWithLinksUseCase = Depends(Provide[Container.list_students_with_links_use_case]),
):
    """Lista alunos com seus professores vinculados (paginado). Só os alunos que o usuário pode ver."""
    return _unwrap(await use_case.execute(page, page_size, name, scope=student_scope_condition(current_user)))


@router.get("/teachers")
@inject
async def list_teachers(
    current_user: dict = Depends(get_current_user),
    use_case: ListLinkableTeachersUseCase = Depends(Provide[Container.list_linkable_teachers_use_case]),
):
    """Lista todos os professores (para preencher o multiselect)."""
    return _unwrap(await use_case.execute())


@router.get("/students/{student_id}/responsibles")
@inject
async def list_student_responsibles(
    student_id: str,
    current_user: dict = Depends(get_current_user),
    use_case: ListStudentResponsiblesUseCase = Depends(Provide[Container.list_student_responsibles_use_case]),
):
    """Professores do aluno em ordem de hierarquia (responsável 1, 2, 3...): alimenta a troca de responsável."""
    return _unwrap(await use_case.execute(student_id))


@router.put("/students/{student_id}/teachers")
@inject
async def set_student_teachers(
    student_id: str,
    body: SetTeachersBody,
    current_user: dict = Depends(require_write(*WRITERS)),
    use_case: SetStudentTeachersUseCase = Depends(Provide[Container.set_student_teachers_use_case]),
):
    return _unwrap(await use_case.execute(student_id, body.teacher_ids))


@router.put("/teachers/{teacher_id}/students")
@inject
async def set_teacher_students(
    teacher_id: str,
    body: SetStudentsBody,
    current_user: dict = Depends(require_write(*WRITERS)),
    use_case: SetTeacherStudentsUseCase = Depends(Provide[Container.set_teacher_students_use_case]),
):
    return _unwrap(await use_case.execute(teacher_id, body.student_ids))


@router.get("/parents")
@inject
async def list_parents(
    current_user: dict = Depends(require_roles(*WRITERS)),
    use_case: ParentLinksUseCases = Depends(Provide[Container.parent_links_use_cases]),
):
    """Contas de responsável que o usuário pode vincular."""
    return _unwrap(await use_case.parents(student_scope_condition(current_user)))


@router.get("/parent-links")
@inject
async def parent_links(
    student_ids: str = Query("", description="ids separados por vírgula"),
    current_user: dict = Depends(require_roles(*WRITERS)),
    use_case: ParentLinksUseCases = Depends(Provide[Container.parent_links_use_cases]),
    database: Database = Depends(Provide[Container.database]),
):
    visible = await accessible_among(database, current_user, student_ids.split(",")[:100])
    return _unwrap(await use_case.by_students(sorted(visible)))


@router.put("/students/{student_id}/parents")
@inject
async def set_student_parents(
    student_id: str,
    body: SetParentsBody,
    current_user: dict = Depends(require_write(*WRITERS)),
    use_case: ParentLinksUseCases = Depends(Provide[Container.parent_links_use_cases]),
    database: Database = Depends(Provide[Container.database]),
):
    await ensure_student_access(database, current_user, student_id)
    return _unwrap(await use_case.set_for_student(student_id, body.parent_ids, student_scope_condition(current_user)))


@router.get("/relations")
@inject
async def relations(
    current_user: dict = Depends(require_write(*WRITERS)),
    use_case: GetRelationsUseCase = Depends(Provide[Container.get_relations_use_case]),
):
    return _unwrap(await use_case.execute())
