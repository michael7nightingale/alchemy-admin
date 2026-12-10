"""Import and export."""

# View attributes are normalized to plain names at startup, which mypy cannot follow.
# mypy: disable-error-code="arg-type,call-arg,index,misc,operator,return-value,union-attr"

import logging
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import SQLAlchemyError
from starlette.requests import Request
from starlette.responses import Response

from .. import importexport
from ..forms import ValidationError

logger = logging.getLogger("alchemy_admin")


class DataHandlers:
    if TYPE_CHECKING:  # attributes come from the class this is mixed into

        def __getattr__(self, name: str) -> Any: ...

    async def export_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "export")
        fmt = "json" if request.query_params.get("format") == "json" else "csv"
        body = await view.db.run(lambda s: importexport.export(view, s, request, request.query_params, fmt))
        media = "application/json" if fmt == "json" else "text/csv; charset=utf-8"
        return Response(
            body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{view.slug}.{fmt}"'}
        )

    async def import_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "import")
        error = ""
        if request.method == "POST":
            form = await self.checked_form(request, max_files=1)
            upload = form.get("file")
            try:
                if not getattr(upload, "filename", "") or upload.size > 5 * 1024 * 1024:
                    raise ValidationError(self.t("Choose a CSV file up to 5 MB."))
                text = (await upload.read()).decode("utf-8-sig")
                created, updated = await view.db.run(lambda s: importexport.import_csv(view, s, request, text))
            except ValidationError as exc:
                error = "; ".join(exc.errors.values())
            except UnicodeDecodeError:
                error = self.t("The file must be UTF-8.")
            except SQLAlchemyError as exc:
                error = self.database_error(exc)
            else:
                await view.after_commit(request, "import", [])
                message = self.t("Imported: {created} new, {updated} updated.", created=created, updated=updated)
                return self.redirect(request, f"/{view.slug}", message)
        columns = [view.fields[n].label for n in view.form_fields if view.fields[n].kind != "file"]
        return self.render(request, "import.html", 400 if error else 200, view=view, error=error, columns=columns)
