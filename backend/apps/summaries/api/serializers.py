from rest_framework import serializers

from ..models import Summary


class StartSummarySerializer(serializers.Serializer):
    request_id = serializers.UUIDField(
        help_text="UUID операции. Повтор с тем же UUID вернёт ту же работу, а не начнёт новую."
    )


class AskSerializer(serializers.Serializer):
    request_id = serializers.UUIDField()
    message = serializers.CharField(max_length=2000)


class SummaryListItemSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField(help_text="running, done, failed или cancelled")

    class Meta:
        model = Summary
        fields = ["id", "title", "created_at", "status"]

    def get_status(self, summary: Summary) -> str:
        # runs уже подгружены в view: берём из них, а не отдельным запросом на каждую сводку.
        summary_runs = [run for run in summary.runs.all() if run.kind == "summary"]
        return summary_runs[0].status if summary_runs else "failed"


class StepSerializer(serializers.Serializer):
    id = serializers.CharField()
    status = serializers.CharField()
    title = serializers.CharField()
    detail = serializers.CharField(required=False)
    duration_ms = serializers.IntegerField(required=False)


class RunSnapshotSerializer(serializers.Serializer):
    run_id = serializers.CharField()
    kind = serializers.CharField()
    status = serializers.CharField()
    steps = StepSerializer(many=True)
    duration_ms = serializers.IntegerField(allow_null=True)
    error = serializers.CharField(help_text="Текст ошибки, если работа не удалась")


class MessageSerializer(serializers.Serializer):
    id = serializers.CharField()
    author = serializers.CharField()
    text = serializers.CharField()
    sources = serializers.ListField(child=serializers.DictField())
    run_id = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField()


class SummaryDetailSerializer(serializers.Serializer):
    id = serializers.CharField()
    title = serializers.CharField()
    created_at = serializers.DateTimeField()
    result = serializers.DictField(allow_null=True, help_text="Сводка v2; null, пока готовится")
    run = RunSnapshotSerializer(allow_null=True)
    messages = MessageSerializer(many=True)
    pending_run_id = serializers.CharField(
        allow_null=True, help_text="Ответ на вопрос, который ещё готовится"
    )
