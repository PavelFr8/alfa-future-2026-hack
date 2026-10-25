import mimetypes

from django.conf import settings
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path, re_path
from django.views.static import serve
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView


async def health(request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("health/", health, name="health"),
    # Вход из интернет-банка по подписанной ссылке.
    path("sso/", include("apps.accounts.sso_urls")),
    # Мониторинг качества — до админки: её последний маршрут ловит все адреса под /admin/.
    path("", include("apps.quality.urls")),
    path("", include("apps.jury.urls")),
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.summaries.urls")),
    path("api/v1/companies/", include("apps.companies.urls")),
    path("api/v1/news/", include("apps.news.urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]

if settings.DEBUG:
    # Локально без nginx фронт раздаёт сам Django; в Docker его отдаёт nginx.
    # Типы прописаны явно: на Windows .js иногда числится text/plain, и браузер
    # отказывается грузить такие модули.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("image/svg+xml", ".svg")
    mimetypes.add_type("font/woff2", ".woff2")
    urlpatterns += [
        # Лендинг команды: страницы, их скрипты и собранные ресурсы.
        path("", serve, {"path": "index.html", "document_root": settings.LANDING_DIR}),
        re_path(
            r"^(?P<path>(?:assets|fonts)/.+|[\w-]+\.(?:html|js|svg))$",
            serve,
            {"document_root": settings.LANDING_DIR},
        ),
        # Модуль «Анализ бизнеса».
        path("app/", serve, {"path": "index.html", "document_root": settings.FRONTEND_DIR}),
        re_path(
            r"^app/(?P<path>(?:src|styles|fonts)/.+|favicon\.svg)$",
            serve,
            {"document_root": settings.FRONTEND_DIR},
        ),
    ]
