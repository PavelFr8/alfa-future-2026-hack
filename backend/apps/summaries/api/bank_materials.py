"""Authenticated access to catalogued bank PDFs; arbitrary file paths are never accepted."""

import hashlib
from pathlib import Path
from tempfile import TemporaryFile

from django.conf import settings
from django.http import FileResponse, Http404
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from agent.bank_materials import load_bank_materials
from apps.accounts.permissions import IsClient


class BankMaterialView(APIView):
    permission_classes = [IsAuthenticated, IsClient]

    @extend_schema(responses={(200, "application/pdf"): bytes})
    def get(self, request, source_id):
        source = next(
            (s for s in load_bank_materials(include_archived=True) if s["source_id"] == source_id),
            None,
        )
        if source is None:
            raise Http404
        provenance = source.get("provenance", {})
        filename = provenance.get("original_file", "")
        root = Path(settings.BANK_MATERIALS_DIR).resolve()
        path = (root / filename).resolve()
        if not filename or path.parent != root or not path.is_file():
            raise Http404
        # Serve the exact verified snapshot, even if the host edits the original in place.
        document = TemporaryFile()
        try:
            with path.open("rb") as original:
                digest = hashlib.sha256()
                for chunk in iter(lambda: original.read(1024 * 1024), b""):
                    digest.update(chunk)
                    document.write(chunk)
            if digest.hexdigest() != provenance.get("original_sha256"):
                raise Http404
            document.seek(0)
            return FileResponse(document, content_type="application/pdf", filename=filename)
        except OSError:
            document.close()
            raise Http404 from None
        except Exception:
            document.close()
            raise
