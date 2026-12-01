"""Helpers for the server-rendered web UI (Jinja2 templates)."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote, unquote, urlencode

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context

from app import __version__
from app.money import format_money, from_minor

TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=TEMPLATES_DIR)


@pass_context
def _money(ctx, minor):
    return format_money(minor, ctx["settings"].currency)


def _label(value) -> str:
    return str(value or "").replace("_", " ").capitalize()


def _with_page(request: Request, page: int) -> str:
    params = dict(request.query_params)
    params["page"] = str(page)
    return f"{request.url.path}?{urlencode(params)}"


templates.env.filters["money"] = _money
templates.env.filters["amount"] = from_minor
templates.env.filters["label"] = _label
templates.env.globals["with_page"] = _with_page


def render(request: Request, name: str, status_code: int = 200, **context):
    """Render a template with the values every page needs (user, settings, flash message)."""
    context.setdefault("errors", {})
    context.setdefault("f", {})
    context.update(
        request=request,
        user=getattr(request.state, "user", None),
        settings=request.app.state.settings,
        version=__version__,
        flash=unquote(request.cookies.get("flash", "")) or None,
    )
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def redirect(url: str, flash: str | None = None) -> RedirectResponse:
    """POST → redirect → GET ("PRG" pattern) so refreshing a page never re-submits a form."""
    response = RedirectResponse(url, status_code=303)
    if flash:
        response.set_cookie("flash", quote(flash), max_age=30, httponly=True, samesite="lax")
    return response


async def form_dict(request: Request) -> dict:
    form = await request.form()
    return {key: value for key, value in form.items() if isinstance(value, str)}


def int_or_none(value: str | None) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None
