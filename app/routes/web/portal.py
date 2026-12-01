"""Tenant portal pages (/portal/...).

Two routers:
* public_router: the invitation link (/portal/setup/<token>) — the tenant has no password yet.
* router: everything else, included in main.py with Depends(require("portal")), so only
  tenant logins get in. Every page then reads data through app/repositories/portal.py,
  which filters by the logged-in tenant's id.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.deps import DB, PortalUser, start_session
from app.errors import AppError, Conflict, NotFound, ValidationFailed
from app.repositories import documents as doc_repo
from app.repositories import portal as repo
from app.repositories import rent as rent_repo
from app.repositories import tenants as tenant_repo
from app.repositories import users as user_repo
from app.routes.web.documents import file_response
from app.schemas import PasswordChange, parse
from app.services import documents as doc_svc
from app.services import portal as svc
from app.services import users as user_svc
from app.web import form_dict, redirect, render

public_router = APIRouter(include_in_schema=False)
router = APIRouter(include_in_schema=False)

CATEGORIES = [("plumbing", "Plumbing / water"), ("heating", "Heating / hot water"), ("electrical", "Electrical"),
              ("appliance", "Appliance"), ("structural", "Walls, windows, doors, roof"), ("pest", "Pests"),
              ("general", "Something else")]


# ------------------------------------------------------------------ invitation link (public)
def _no_store(response):
    response.headers["Cache-Control"] = "no-store"   # don't keep a page with a secret link in caches
    return response


@public_router.get("/portal/setup/{token}")
def setup_page(request: Request, token: str, conn: DB):
    invite = svc.find_invite(conn, token)
    return _no_store(render(request, "portal/setup.html", 200 if invite else 404, invite=invite, token=token))


@public_router.post("/portal/setup/{token}")
async def setup_submit(request: Request, token: str, conn: DB):
    f = await form_dict(request)
    try:
        row = svc.accept_invite(conn, token, f.get("password", ""), f.get("confirm_password", ""))
    except NotFound:
        return _no_store(render(request, "portal/setup.html", 404, invite=None, token=token))
    except ValidationFailed as exc:
        return _no_store(render(request, "portal/setup.html", 422, invite=svc.find_invite(conn, token),
                                token=token, errors=exc.field_errors))
    response = redirect("/portal", "Your password is set. Welcome to your tenant portal.")
    start_session(response, request, row)
    return response


# ------------------------------------------------------------------ portal pages (tenant only)
def _demo_upload_blocked(request: Request) -> bool:
    return request.app.state.settings.demo_mode


@router.get("/portal")
def home(request: Request, conn: DB, user: PortalUser):
    tid = user.tenant_id
    return render(request, "portal/home.html", tenant=tenant_repo.get(conn, tid), leases=repo.leases(conn, tid),
                  repairs=repo.repairs(conn, tid)[:5], documents=repo.documents(conn, tid),
                  can_report=bool(repo.active_units(conn, tid)))


@router.get("/portal/leases/{lease_id}")
def lease_page(request: Request, lease_id: int, conn: DB, user: PortalUser):
    lease = svc.my_lease(conn, user.tenant_id, lease_id)
    return render(request, "portal/lease.html", lease=lease, statement=rent_repo.statement(conn, lease_id),
                  documents=doc_repo.for_entity(conn, "lease", lease_id))


@router.get("/portal/repairs")
def repairs_page(request: Request, conn: DB, user: PortalUser):
    tid = user.tenant_id
    return render(request, "portal/repairs.html", repairs=repo.repairs(conn, tid),
                  can_report=bool(repo.active_units(conn, tid)))


def _repair_form(request, conn, user, f, errors=None, status_code=200):
    units = repo.active_units(conn, user.tenant_id)
    if not units:
        raise Conflict("You can report repairs while you have an active tenancy.")
    return render(request, "portal/repair_form.html", status_code, units=units, categories=CATEGORIES,
                  urgent_help=svc.URGENT_HELP, f=f, errors=errors or {})


@router.get("/portal/repairs/new")
def repair_new(request: Request, conn: DB, user: PortalUser):
    units = repo.active_units(conn, user.tenant_id)
    return _repair_form(request, conn, user, {"unit_id": units[0]["id"] if len(units) == 1 else "",
                                              "category": "general"})


@router.post("/portal/repairs/new")
async def repair_create(request: Request, conn: DB, user: PortalUser):
    f = await form_dict(request)
    try:
        item = svc.report_repair(conn, user.tenant_id, f, actor=user)
    except ValidationFailed as exc:
        return _repair_form(request, conn, user, f, exc.field_errors, 422)
    return redirect(f"/portal/repairs/{item['id']}", "Thanks — your repair request has been sent to the team.")


@router.get("/portal/repairs/{request_id}")
def repair_page(request: Request, request_id: int, conn: DB, user: PortalUser):
    item = svc.my_repair(conn, user.tenant_id, request_id)
    return render(request, "portal/repair.html", item=item, notes=repo.visible_notes(conn, request_id),
                  documents=doc_repo.for_entity(conn, "maintenance", request_id),
                  uploads_off=_demo_upload_blocked(request))


@router.post("/portal/repairs/{request_id}/comments")
async def repair_comment(request: Request, request_id: int, conn: DB, user: PortalUser):
    f = await form_dict(request)
    try:
        svc.add_comment(conn, user.tenant_id, request_id, f.get("body", ""), actor=user)
    except (ValidationFailed, Conflict) as exc:
        return redirect(f"/portal/repairs/{request_id}", exc.message)
    return redirect(f"/portal/repairs/{request_id}#updates", "Message sent.")


@router.post("/portal/repairs/{request_id}/photos")
async def repair_photo(request: Request, request_id: int, conn: DB, user: PortalUser):
    svc.my_repair(conn, user.tenant_id, request_id)           # 404 unless it's this tenant's repair
    settings = request.app.state.settings
    doc_svc.check_can_change(settings, user)                  # off in the public demo
    form = await request.form()
    upload = form.get("file")
    if upload is None or isinstance(upload, str):
        return redirect(f"/portal/repairs/{request_id}", "Choose a photo to upload.")
    try:
        doc = doc_svc.save_upload(conn, settings.upload_dir, settings.max_upload_mb, "maintenance", request_id,
                                  upload.filename, upload.file, actor=user)
    except AppError as exc:
        return redirect(f"/portal/repairs/{request_id}", f"Upload failed: {exc.message}")
    finally:
        await upload.close()
    return redirect(f"/portal/repairs/{request_id}", f"Uploaded {doc['original_name']}.")


@router.get("/portal/documents/{doc_id}")
def document(request: Request, doc_id: int, conn: DB, user: PortalUser, download: int = 0):
    doc = doc_repo.get(conn, doc_id)
    if not doc or not svc.can_see_document(conn, user.tenant_id, doc):
        raise NotFound("Document not found.")
    doc, path = doc_svc.get_document(conn, request.app.state.settings, doc_id)
    return file_response(doc, path, bool(download))


@router.get("/portal/account")
def account(request: Request, user: PortalUser):
    return render(request, "portal/account.html")


@router.post("/portal/account/password")
async def account_password(request: Request, conn: DB, user: PortalUser):
    f = await form_dict(request)
    if svc.is_shared_demo_login(request.app.state.settings, user.email):
        return render(request, "portal/account.html", 403,
                      errors={"__all__": "This is a shared demo login, so its password can't be changed."})
    try:
        data = parse(PasswordChange, f)
        user_svc.change_own_password(conn, user, data.current_password, data.new_password)
    except ValidationFailed as exc:
        return render(request, "portal/account.html", 422, errors=exc.field_errors)
    response = redirect("/portal/account", "Password changed.")
    start_session(response, request, user_repo.get(conn, user.id))
    return response
