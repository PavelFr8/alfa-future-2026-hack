import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_asgi_application()

# Настройки читаем после get_asgi_application(): он и загружает Django.
from django.conf import settings  # noqa: E402

if settings.DEBUG:
    from django.contrib.staticfiles.handlers import ASGIStaticFilesHandler

    # Под uvicorn без nginx статику админки отдаёт Django — только в разработке.
    application = ASGIStaticFilesHandler(application)
