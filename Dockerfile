FROM python:3.12-slim-bookworm AS backend
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DJANGO_SETTINGS_MODULE=config.settings
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN python -m pip install -r requirements.txt \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home app
RUN mkdir -p /app/reports && chown app:app /app/reports
COPY --chown=app:app backend/ /app/
COPY --chmod=755 entrypoint.sh /app/entrypoint.sh
USER app
EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "config.asgi:application", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]

FROM backend AS static-builder
RUN DJANGO_SECRET_KEY=build-only-not-a-runtime-secret DATABASE_ENGINE=sqlite \
    STATIC_ROOT=/tmp/static python manage.py collectstatic --noinput

FROM node:24-bookworm-slim AS landing-builder
WORKDIR /landing
RUN npm install --global pnpm@11.25.0
COPY landing/package.json landing/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY landing/ ./
RUN pnpm build

FROM nginx:stable-alpine AS nginx
COPY nginx/default.conf /etc/nginx/conf.d/default.conf
COPY --from=static-builder /tmp/static/ /data/static/
# Лендинг собирается из тех же исходников, которые проверяет CI.
COPY --from=landing-builder /landing/dist/ /usr/share/nginx/html/
# Модуль «Анализ бизнеса» без сборки — только файлы, которые отдаются браузеру.
COPY frontend/index.html frontend/favicon.svg /usr/share/nginx/html/app/
COPY frontend/src /usr/share/nginx/html/app/src
COPY frontend/styles /usr/share/nginx/html/app/styles
COPY frontend/fonts /usr/share/nginx/html/app/fonts
