import re

from django.db.models import Count
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ..application.maintenance import collect_status
from ..application.search import CompanyNotFound, SearchQuery, UnknownTopic
from ..application.warmup import build_warmup_plan
from ..container import get_parser
from ..models import Article, Topic
from .serializers import (
    ArticleSerializer,
    ParserStatusSerializer,
    SearchRequestSerializer,
    SearchResponseSerializer,
    TopicSerializer,
    TopicStateSerializer,
    WarmupStartedSerializer,
)

CALLER_NAME = re.compile(r"^[a-z0-9_-]{1,32}$")


def caller_of(request) -> str:
    """Кто обратился к парсеру — для журнала вызовов. Агент передаёт заголовок X-Caller: agent."""
    name = request.headers.get("X-Caller", "").strip().lower()
    if not CALLER_NAME.match(name):
        name = "api"
    return f"{name}:{request.user.get_username()}"


class NewsSearchView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "news_search"

    @extend_schema(
        request=SearchRequestSerializer,
        responses={200: SearchResponseSerializer},
        parameters=[
            OpenApiParameter(
                "X-Caller",
                str,
                OpenApiParameter.HEADER,
                required=False,
                description="Кто вызывает парсер: agent, front и т. п. Пишется в журнал.",
            )
        ],
    )
    def post(self, request):
        parser = get_parser()
        form = SearchRequestSerializer(
            data=request.data,
            context={
                "oldest_date": parser.search.oldest_allowed_date(),
                "window_days": parser.settings.window_days,
            },
        )
        form.is_valid(raise_exception=True)
        params = form.validated_data

        query = SearchQuery(
            company_id=params.get("company_id"),
            topic_ids=tuple(params["topics"]),
            keywords=tuple(params["keywords"]),
            date_from=params.get("date_from"),
            date_to=params.get("date_to"),
            limit=params["limit"],
            include_text=params["include_text"],
            caller=caller_of(request),
        )
        try:
            result = parser.search.search(query)
        except CompanyNotFound:
            raise NotFound("Компания не найдена.") from None
        except UnknownTopic as error:
            raise ValidationError({"topics": [f"Неизвестная тема: {error}"]}) from None
        return Response(SearchResponseSerializer(result).data)


class ArticleDetailView(generics.RetrieveAPIView):
    queryset = Article.objects.prefetch_related("topics")
    serializer_class = ArticleSerializer
    lookup_url_kwarg = "article_id"


class TopicListView(generics.ListAPIView):
    """Темы в кэше парсера: когда загружались и сколько статей по ним есть."""

    serializer_class = TopicSerializer
    pagination_class = None

    def get_queryset(self):
        return Topic.objects.annotate(article_count=Count("articles"))

    def get_serializer_context(self):
        parser = get_parser()
        return {
            **super().get_serializer_context(),
            "now": parser.clock.now(),
            "topic_ttl": parser.settings.topic_ttl,
        }


class CompanyTopicsView(APIView):
    """Темы, которые парсер подбирает компании, и признаки, по которым они выбраны."""

    @extend_schema(responses={200: TopicStateSerializer(many=True)})
    def get(self, request, company_id: str):
        search = get_parser().search
        try:
            matches = search.resolve_topics(SearchQuery(company_id=company_id))
        except CompanyNotFound:
            raise NotFound("Компания не найдена.") from None
        return Response(TopicStateSerializer(search.topic_states(matches), many=True).data)


class WarmupView(APIView):
    """Прогрев кэша в фоне. Ходит во внешние источники, поэтому только для администраторов."""

    permission_classes = [IsAdminUser]

    @extend_schema(request=None, responses={202: WarmupStartedSerializer})
    def post(self, request):
        parser = get_parser()
        plan = build_warmup_plan()
        parser.background.submit(parser.warmup.run, plan)
        return Response(
            WarmupStartedSerializer({"topics": [spec.id for spec in plan]}).data,
            status=status.HTTP_202_ACCEPTED,
        )


class ParserStatusView(APIView):
    """Состояние парсера для эксплуатации: источник, свежесть кэша, очередь текстов."""

    permission_classes = [IsAdminUser]

    @extend_schema(responses={200: ParserStatusSerializer})
    def get(self, request):
        parser = get_parser()
        summary = collect_status(parser.clock.now(), parser.settings, parser.using_backup_source)
        return Response(ParserStatusSerializer(summary).data)
