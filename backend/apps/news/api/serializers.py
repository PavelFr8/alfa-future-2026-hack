from rest_framework import serializers

from ..domain.topics import freshness
from ..models import Article, Topic

SCHEMA_VERSION = "0.1"
# Парсер отдаёт только внешние новости; аналитику банка и выводы модели добавляет агент.
PROVENANCE = "external_news"


class SearchRequestSerializer(serializers.Serializer):
    company_id = serializers.CharField(required=False, max_length=32)
    topics = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, default=list, max_length=20
    )
    keywords = serializers.ListField(
        child=serializers.CharField(min_length=2, max_length=100),
        required=False,
        default=list,
        max_length=5,
    )
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    limit = serializers.IntegerField(required=False, default=20, min_value=1, max_value=100)
    include_text = serializers.BooleanField(required=False, default=False)

    def validate(self, data):
        if not (data.get("company_id") or data["topics"] or data["keywords"]):
            raise serializers.ValidationError("Укажите company_id, topics или keywords.")
        date_from, date_to = data.get("date_from"), data.get("date_to")
        if date_from and date_to and date_from > date_to:
            raise serializers.ValidationError({"date_from": "date_from позже date_to."})
        oldest = self.context["oldest_date"]
        if date_from and date_from < oldest:
            raise serializers.ValidationError(
                {
                    "date_from": f"Парсер хранит новости за последние "
                    f"{self.context['window_days']} дней: не раньше {oldest}."
                }
            )
        return data


class OutletSerializer(serializers.Serializer):
    name = serializers.CharField()
    domain = serializers.CharField()


class RelevanceSerializer(serializers.Serializer):
    score = serializers.FloatField()
    matched_by = serializers.ListField(child=serializers.CharField())


class FoundArticleSerializer(serializers.Serializer):
    id = serializers.CharField()
    cluster_id = serializers.CharField()
    cluster_size = serializers.IntegerField()
    title = serializers.CharField()
    lead = serializers.CharField()
    text = serializers.CharField(allow_null=True)
    url = serializers.CharField(allow_null=True)
    source_link = serializers.CharField()
    source = OutletSerializer()
    also_reported_by = OutletSerializer(many=True)
    published_at = serializers.DateTimeField()
    enrich_status = serializers.CharField()
    topics = serializers.ListField(child=serializers.CharField(), source="topic_ids")
    relevance = RelevanceSerializer(source="*")
    provenance = serializers.SerializerMethodField()

    def get_provenance(self, article) -> str:
        return PROVENANCE


class TopicStateSerializer(serializers.Serializer):
    id = serializers.CharField()
    kind = serializers.CharField()
    title = serializers.CharField()
    weight = serializers.FloatField()
    matched_by = serializers.ListField(child=serializers.CharField())
    freshness = serializers.CharField()
    fetched_at = serializers.DateTimeField(allow_null=True)
    from_cache = serializers.BooleanField()
    pending = serializers.BooleanField()
    last_error = serializers.CharField()


class WindowSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()


class SearchResponseSerializer(serializers.Serializer):
    schema_version = serializers.SerializerMethodField()
    request_id = serializers.CharField()
    company_id = serializers.CharField(allow_null=True)
    as_of = serializers.DateTimeField()
    window = WindowSerializer(source="*")
    partial = serializers.BooleanField()
    pending_topics = serializers.ListField(child=serializers.CharField())
    topics = TopicStateSerializer(many=True)
    articles = FoundArticleSerializer(many=True)

    def get_schema_version(self, result) -> str:
        return SCHEMA_VERSION


class ArticleSourceSerializer(serializers.Serializer):
    name = serializers.CharField(source="source_name")
    domain = serializers.CharField(source="source_domain")


class ArticleSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()
    source = ArticleSourceSerializer(source="*")
    topics = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    provenance = serializers.SerializerMethodField()

    class Meta:
        model = Article
        fields = [
            "id",
            "title",
            "lead",
            "text",
            "url",
            "source_link",
            "source",
            "published_at",
            "fetched_at",
            "cluster_id",
            "enrich_status",
            "enriched_at",
            "topics",
            "provenance",
        ]

    def get_url(self, article: Article) -> str | None:
        return article.url or None

    def get_provenance(self, article: Article) -> str:
        return PROVENANCE


class TopicSerializer(serializers.ModelSerializer):
    article_count = serializers.IntegerField(read_only=True)
    freshness = serializers.SerializerMethodField()

    class Meta:
        model = Topic
        fields = [
            "id",
            "kind",
            "title",
            "queries",
            "fetched_at",
            "freshness",
            "article_count",
            "last_error",
        ]

    def get_freshness(self, topic: Topic) -> str:
        return freshness(topic.fetched_at, self.context["now"], self.context["topic_ttl"])


class WarmupStartedSerializer(serializers.Serializer):
    topics = serializers.ListField(child=serializers.CharField())


class ParserStatusSerializer(serializers.Serializer):
    using_backup_source = serializers.BooleanField()
    topics_total = serializers.IntegerField()
    topics_fresh = serializers.IntegerField()
    topics_failing = serializers.IntegerField()
    articles_total = serializers.IntegerField()
    articles_with_text = serializers.IntegerField()
    text_queue = serializers.IntegerField()
    searches_last_hour = serializers.IntegerField()
    last_search_at = serializers.DateTimeField(allow_null=True)
