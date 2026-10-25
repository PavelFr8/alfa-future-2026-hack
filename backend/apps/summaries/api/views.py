from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import IsClient

from ..application.answer_pipeline import message_payload
from ..application.runs import RequestConflict, snapshot
from ..container import get_runner
from ..models import Feedback, Message, Run, Summary
from .serializers import (
    AskSerializer,
    FeedbackSerializer,
    StartSummarySerializer,
    SummaryDetailSerializer,
    SummaryListItemSerializer,
)
from .streaming import encode, event_stream

STREAM_DESCRIPTION = (
    "С `Accept: text/event-stream` — поток событий: started, step…, затем result, error или "
    "cancelled. С `Accept: application/json` — 202 с run_id и summary_id, результат "
    "появится в GET /api/v1/summaries/{id}/."
)


class EventStreamRenderer(BaseRenderer):
    media_type = "text/event-stream"
    format = "sse"
    charset = "utf-8"

    def render(self, data, accepted_media_type=None, renderer_context=None) -> bytes:
        # Обычный ответ попадает сюда, только если стрим не начался: ошибка в запросе,
        # нет доступа. Отдаём его одним событием error — фронт достанет текст из строки data.
        payload = data if isinstance(data, dict) else {"detail": data}
        return encode(0, "error", payload).encode()


@method_decorator(never_cache, name="dispatch")
class RunView(APIView):
    """Общее для ручек, которые запускают работу агента и отдают её ход."""

    permission_classes = [IsAuthenticated, IsClient]
    renderer_classes = [JSONRenderer, EventStreamRenderer]
    throttle_scope = ""
    throttled_methods = ("POST",)

    def handle_exception(self, exc):
        if isinstance(exc, RequestConflict):
            return Response(
                {"detail": "Этот request_id уже использован для другого запроса."},
                status=status.HTTP_409_CONFLICT,
            )
        return super().handle_exception(exc)

    def get_throttles(self):
        if self.request.method in self.throttled_methods and self.throttle_scope:
            return [ScopedRateThrottle()]
        return []

    def respond(self, run: Run):
        if self.request.accepted_renderer.media_type == EventStreamRenderer.media_type:
            return event_stream(run.pk)
        # Без стриминга результат не ждём: ожидание заняло бы поток, в котором Django под ASGI
        # выполняет все синхронные ручки. Результат клиент заберёт из GET /summaries/{id}/.
        return Response(
            {"run_id": run.pk, "summary_id": run.summary_id, "status": run.status},
            status=status.HTTP_202_ACCEPTED,
        )


class SummaryListView(RunView):
    throttle_scope = "summaries"

    @extend_schema(responses={200: SummaryListItemSerializer(many=True)})
    def get(self, request):
        """История сводок клиента, новые сверху."""
        summaries = Summary.objects.filter(user=request.user).prefetch_related("runs")[:50]
        return Response(SummaryListItemSerializer(summaries, many=True).data)

    @extend_schema(
        request=StartSummarySerializer,
        responses={200: OpenApiResponse(description=STREAM_DESCRIPTION)},
    )
    def post(self, request):
        """Новая сводка для компании и роли клиента. Их сервер берёт из учётки, не из запроса."""
        form = StartSummarySerializer(data=request.data)
        form.is_valid(raise_exception=True)
        run = get_runner().start_summary(request.user, form.validated_data["request_id"])
        return self.respond(run)


class SummaryDetailView(RunView):
    @extend_schema(responses={200: SummaryDetailSerializer})
    def get(self, request, summary_id: str):
        """Сводка с ходом её подготовки и диалогом уточнений."""
        summary = get_object_or_404(Summary.objects.filter(user=request.user), pk=summary_id)
        summary_run = summary.runs.filter(kind=Run.Kind.SUMMARY).first()
        pending = summary.runs.filter(kind=Run.Kind.ANSWER, status=Run.Status.RUNNING).first()
        data = {
            "id": summary.pk,
            "title": summary.title,
            "created_at": summary.created_at,
            "result": summary.result,
            "run": snapshot(summary_run) if summary_run else None,
            # Вопросы, на которые ответа так и не было, не показываем: клиент задал их заново.
            "messages": [
                message_payload(message)
                for message in summary.messages.exclude(
                    run__status__in=[Run.Status.FAILED, Run.Status.CANCELLED]
                )
            ],
            "pending_run_id": pending.pk if pending else None,
            "feedback": [
                feedback_payload(feedback)
                for feedback in summary.feedback.filter(user=request.user)
            ],
        }
        return Response(SummaryDetailSerializer(data).data)


class MessageListView(RunView):
    throttle_scope = "questions"

    @extend_schema(
        request=AskSerializer, responses={200: OpenApiResponse(description=STREAM_DESCRIPTION)}
    )
    def post(self, request, summary_id: str):
        """Уточняющий вопрос по готовой сводке."""
        summary = get_object_or_404(Summary.objects.filter(user=request.user), pk=summary_id)
        if summary.result is None:
            return Response({"detail": "Сводка ещё не готова."}, status=status.HTTP_409_CONFLICT)
        form = AskSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        run = get_runner().ask(
            request.user,
            summary,
            form.validated_data["request_id"],
            form.validated_data["message"].strip(),
        )
        return self.respond(run)


def feedback_payload(feedback: Feedback) -> dict:
    return {
        "message_id": str(feedback.message_id) if feedback.message_id else None,
        "verdict": feedback.verdict,
        "reasons": feedback.reasons,
        "comment": feedback.comment,
    }


@method_decorator(never_cache, name="dispatch")
class FeedbackView(APIView):
    permission_classes = [IsAuthenticated, IsClient]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "feedback"

    @extend_schema(request=FeedbackSerializer, responses={200: FeedbackSerializer})
    def put(self, request, summary_id: str):
        """Оценка сводки или ответа на вопрос. Повторная оценка заменяет прежнюю."""
        summary = get_object_or_404(Summary.objects.filter(user=request.user), pk=summary_id)
        if summary.result is None:
            return Response({"detail": "Сводка ещё не готова."}, status=status.HTTP_409_CONFLICT)
        form = FeedbackSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        message = None
        if data.get("message_id"):
            answers = summary.messages.filter(author=Message.Author.ASSISTANT)
            message = get_object_or_404(answers, pk=data["message_id"])
        useful = data["verdict"] == Feedback.Verdict.USEFUL
        feedback, _ = Feedback.objects.update_or_create(
            user=request.user,
            summary=summary,
            message=message,
            defaults={
                "verdict": data["verdict"],
                "reasons": [] if useful else list(dict.fromkeys(data.get("reasons", []))),
                "comment": data.get("comment", "").strip(),
            },
        )
        return Response(feedback_payload(feedback))


class RunEventsView(RunView):
    renderer_classes = [EventStreamRenderer, JSONRenderer]
    throttle_scope = "streams"
    throttled_methods = ("GET",)

    @extend_schema(responses={200: OpenApiResponse(description="Поток событий работы, см. выше.")})
    def get(self, request, run_id: str):
        """Дочитать события работы после обрыва соединения: с заголовком Last-Event-ID."""
        run = get_object_or_404(Run.objects.filter(user=request.user), pk=run_id)
        raw = request.headers.get("Last-Event-ID") or request.query_params.get("after", "0")
        # isascii: str.isdigit() пропускает «²», а int() на нём падает.
        after = int(raw) if len(raw) <= 10 and raw.isascii() and raw.isdigit() else 0
        if after > 2**31 - 1:
            after = 0
        return event_stream(run.pk, after=after)


class RunCancelView(RunView):
    @extend_schema(request=None, responses={202: None, 409: None})
    def post(self, request, run_id: str):
        """Остановить работу. Агент заметит это перед следующим шагом."""
        run = get_object_or_404(Run.objects.filter(user=request.user), pk=run_id)
        if not get_runner().cancel(run):
            return Response({"detail": "Работа уже завершилась."}, status=status.HTTP_409_CONFLICT)
        return Response(status=status.HTTP_202_ACCEPTED)
