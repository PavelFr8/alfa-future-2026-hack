from django.conf import settings
from django.db import models


class Role(models.TextChoices):
    """Роль клиента в компании: от неё зависит, на что сводка обращает внимание."""

    CEO = "ceo", "Генеральный директор"
    CFO = "cfo", "Финансовый директор"
    ACCOUNTANT = "accountant", "Главный бухгалтер"
    PROCUREMENT = "procurement", "Директор по закупкам"
    ENGINEER = "engineer", "Главный инженер"


class ClientAccount(models.Model):
    """Клиент банка: пользователь, его компания и роль в ней.

    В банке эту связку знает его система входа. Как бы клиент ни вошёл — по паролю, cookie
    или токену, — компанию и роль API берёт отсюда, а не из тела запроса.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="client"
    )
    # Не внешний ключ: импорт CSV пересоздаёт компании, и учётки удалились бы вместе с ними.
    company_id = models.CharField("id компании (SYNTHETIC_U)", max_length=32)
    # В датасете компании обезличены, поэтому название для показа задаётся здесь.
    company_title = models.CharField("название для показа", max_length=255)
    role = models.CharField("роль", max_length=16, choices=Role.choices)
    is_demo = models.BooleanField("демо-клиент", default=False)

    class Meta:
        verbose_name = "клиент"
        verbose_name_plural = "клиенты"

    def __str__(self) -> str:
        return f"{self.user.get_username()} — {self.company_title}"
