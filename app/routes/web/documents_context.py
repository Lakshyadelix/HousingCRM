"""Template values for the Documents panel on tenant, lease and maintenance pages."""

from __future__ import annotations

from fastapi import Request

from app.services import documents as doc_svc


def doc_context(request: Request, conn, entity_type: str, entity_id: int) -> dict:
    settings = request.app.state.settings
    user = getattr(request.state, "user", None)
    can_change = bool(user and user.can_edit and not (settings.demo_mode and not user.is_admin))
    return {"documents": doc_svc.list_for(conn, entity_type, entity_id), "can_change_docs": can_change}
