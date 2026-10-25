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


class BankLogin(models.Model):
    """Вход из интернет-банка по подписанной ссылке.

    Номер ссылки уникален: вторая попытка войти по той же ссылке упирается в него.
    """

    jti = models.CharField("номер ссылки", max_length=64, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bank_logins"
    )
    company_id = models.CharField("id компании", max_length=32)
    role = models.CharField("роль", max_length=16, choices=Role.choices)
    # Кто подписал ссылку вместо банка: демо-банк стенда или сотрудник из админки.
    issued_by = models.CharField("кто выдал ссылку", max_length=150, blank=True)
    created_at = models.DateTimeField("время входа", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "вход из банка"
        verbose_name_plural = "входы из банка"

    def __str__(self) -> str:
        return f"{self.user.get_username()} — {self.created_at:%d.%m.%Y %H:%M}"
