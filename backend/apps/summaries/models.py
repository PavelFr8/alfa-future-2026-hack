import secrets

from django.conf import settings
from django.db import models


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def new_summary_id() -> str:
    return _new_id("sum")


def new_conversation_id() -> str:
    return _new_id("conv")


def new_run_id() -> str:
    return _new_id("run")


class Summary(models.Model):
    """Сводка для клиента: что подготовил агент и диалог уточнений по ней."""

    id = models.CharField(primary_key=True, max_length=24, default=new_summary_id, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="summaries"
    )
    # Компания и роль на момент запроса: у пользователя они могут поменяться, а у сводки — нет.
    company_id = models.CharField(max_length=32)
    role = models.CharField(max_length=16)
    conversation_id = models.CharField(
        max_length=24, unique=True, default=new_conversation_id, editable=False
    )
    title = models.CharField(max_length=255, blank=True)
    result = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "сводка"
        verbose_name_plural = "сводки"

    def __str__(self) -> str:
        return self.title or self.pk


class Run(models.Model):
    """Одна работа агента — подготовка сводки или ответ на вопрос. Её шаги видит клиент."""

    class Kind(models.TextChoices):
        SUMMARY = "summary", "Сводка"
        ANSWER = "answer", "Ответ на вопрос"

    class Status(models.TextChoices):
        RUNNING = "running", "Выполняется"
        DONE = "done", "Готово"
        FAILED = "failed", "Ошибка"
        CANCELLED = "cancelled", "Остановлено"

    id = models.CharField(primary_key=True, max_length=24, default=new_run_id, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="runs"
    )
    summary = models.ForeignKey(Summary, on_delete=models.CASCADE, related_name="runs")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    # Ключ идемпотентности от фронта: повтор запроса возвращает ту же работу, а не новую.
    request_id = models.UUIDField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RUNNING)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "request_id"], name="unique_run_request")
        ]
        verbose_name = "работа агента"
        verbose_name_plural = "работы агента"

    def __str__(self) -> str:
        return f"{self.pk} ({self.kind}, {self.status})"


class RunEvent(models.Model):
    """Событие работы: старт, шаг, результат или ошибка. Стрим отдаёт их фронту по порядку."""

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="events")
    seq = models.PositiveIntegerField()
    kind = models.CharField(max_length=16)
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["run", "seq"]
        constraints = [models.UniqueConstraint(fields=["run", "seq"], name="unique_run_event")]


class Message(models.Model):
    """Реплика в диалоге по сводке."""

    class Author(models.TextChoices):
        USER = "user", "Клиент"
        ASSISTANT = "assistant", "Агент"

    summary = models.ForeignKey(Summary, on_delete=models.CASCADE, related_name="messages")
    run = models.ForeignKey(
        Run, on_delete=models.SET_NULL, null=True, blank=True, related_name="messages"
    )
    author = models.CharField(max_length=16, choices=Author.choices)
    text = models.TextField()
    # Статьи, на которые ссылается ответ: номер [n] в тексте — позиция в этом списке.
    sources = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["summary", "pk"]
        verbose_name = "сообщение"
        verbose_name_plural = "сообщения"


class Feedback(models.Model):
    """Оценка клиента: помогла ли сводка или ответ на вопрос. По ним считаются метрики качества."""

    class Verdict(models.TextChoices):
        USEFUL = "useful", "Полезно"
        NOT_USEFUL = "not_useful", "Не помогло"

    class Reason(models.TextChoices):
        WRONG_FACTS = "wrong_facts", "Неверные факты или цифры"
        NOT_RELEVANT = "not_relevant", "Не про мою компанию"
        NO_ACTION = "no_action", "Непонятно, что делать"
        UNCLEAR = "unclear", "Сложно читать"
        STALE = "stale", "Старые новости"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="feedback"
    )
    summary = models.ForeignKey(Summary, on_delete=models.CASCADE, related_name="feedback")
    # Пусто — оценка всей сводки, иначе — ответа на вопрос.
    message = models.ForeignKey(
        Message, on_delete=models.CASCADE, null=True, blank=True, related_name="feedback"
    )
    verdict = models.CharField(max_length=16, choices=Verdict.choices)
    reasons = models.JSONField(default=list, blank=True)
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "summary"],
                condition=models.Q(message__isnull=True),
                name="unique_summary_feedback",
            ),
            models.UniqueConstraint(
                fields=["user", "message"],
                condition=models.Q(message__isnull=False),
                name="unique_answer_feedback",
            ),
        ]
        verbose_name = "отзыв клиента"
        verbose_name_plural = "отзывы клиентов"
