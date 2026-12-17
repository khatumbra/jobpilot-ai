"""Documents, application assistance and tracker endpoints."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Body
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.agents import application_agent, cover_letter_agent, resume_generator_agent, tracking_agent
from app.backend.routes.common import application_out, material_out
from app.backend.schemas import (
    APPLICATION_STATUSES, MAX_QUESTIONS, ApplicationUpdate, ApprovalRequest, ScreeningAnswer,
)
from app.database import repositories as repo
from app.database.connection import session_scope
from app.database.models import Application, Event, Job, Material
from app.services import document_generator
from app.utils.helpers import safe_filename, strip_control_chars

router = APIRouter(tags=["applications"])
Kind = Literal["resume", "cover_letter"]


class ContentRequest(BaseModel):
    content: str = Field(min_length=1, max_length=30_000)

    @field_validator("content")
    @classmethod
    def _no_control_chars(cls, value: str) -> str:
        # Invisible characters pasted from PDFs would make the DOCX export fail later.
        value = strip_control_chars(value)
        if not value.strip():
            raise ValueError("The document is empty")
        return value


class PrepareRequest(BaseModel):
    job_id: int
    resume_material_id: int | None = None
    cover_material_id: int | None = None


class AssistRequest(BaseModel):
    mode: Literal["manual", "browser"] = "manual"
    submit: bool = False


@router.post("/materials/{job_id}/{kind}", status_code=201)
def generate_material(job_id: int, kind: Kind):
    agent = resume_generator_agent if kind == "resume" else cover_letter_agent
    with session_scope() as session:
        return material_out(agent.generate(session, job_id))


@router.get("/materials")
def list_materials(job_id: int):
    with session_scope() as session:
        rows = session.scalars(select(Material).where(Material.job_id == job_id).order_by(Material.id.desc()))
        return [material_out(m) for m in rows]


@router.put("/materials/{material_id}")
def edit_material(material_id: int, request: ContentRequest):
    with session_scope() as session:
        return material_out(resume_generator_agent.edit(session, material_id, request.content))


@router.get("/materials/{material_id}/export/{fmt}")
def export_material(material_id: int, fmt: Literal["pdf", "docx"]):
    with session_scope() as session:
        material = repo.get_or_404(session, Material, material_id)
        job = repo.get_or_404(session, Job, material.job_id)
        name = f"{material.kind}_{safe_filename(job.company)}_v{material.version}.{fmt}"
        content = material.content
    if fmt == "pdf":
        data, media = document_generator.to_pdf(content), "application/pdf"
    else:
        data = document_generator.to_docx(content)
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/statuses")
def statuses():
    return APPLICATION_STATUSES


@router.get("/applications")
def list_applications(status: str = "", search: str = "", sort: str = "updated"):
    with session_scope() as session:
        return [application_out(session, a)
                for a in tracking_agent.list_applications(session, status, search, sort)]


@router.get("/applications/{application_id}")
def get_application(application_id: int):
    with session_scope() as session:
        application = repo.get_or_404(session, Application, application_id)
        data = application_out(session, application, detail=True)
        data["history"] = [
            {"when": e.created_at.isoformat(timespec="minutes"), "message": e.message}
            for e in session.scalars(select(Event).where(Event.application_id == application_id).order_by(Event.id))
        ]
        return data


@router.patch("/applications/{application_id}")
def update_application(application_id: int, change: ApplicationUpdate):
    with session_scope() as session:
        return application_out(session, tracking_agent.update(session, application_id, change))


@router.delete("/applications/{application_id}", status_code=204)
def delete_application(application_id: int):
    with session_scope() as session:
        session.delete(repo.get_or_404(session, Application, application_id))


@router.post("/applications/prepare")
def prepare(request: PrepareRequest):
    with session_scope() as session:
        application = application_agent.prepare(
            session, request.job_id, resume_material_id=request.resume_material_id,
            cover_material_id=request.cover_material_id,
        )
        return application_out(session, application, detail=True)


@router.put("/applications/{application_id}/answers")
def set_answers(application_id: int, answers: Annotated[list[ScreeningAnswer], Body(max_length=MAX_QUESTIONS)]):
    with session_scope() as session:
        return application_out(session, application_agent.set_answers(session, application_id, answers), detail=True)


@router.post("/applications/{application_id}/approve")
def approve(application_id: int, request: ApprovalRequest):
    with session_scope() as session:
        return application_out(session, application_agent.approve(session, application_id, request), detail=True)


@router.post("/applications/{application_id}/assist")
def assist(application_id: int, request: AssistRequest):
    with session_scope() as session:
        return application_agent.assist(session, application_id, request.mode, request.submit)


@router.post("/applications/{application_id}/confirm-submitted")
def confirm(application_id: int):
    with session_scope() as session:
        return application_out(session, application_agent.confirm_submitted(session, application_id))
