"""Демо-клиенты: шесть компаний из датасета кейса из разных отраслей, роли — все пять."""

from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db import transaction

from .models import ClientAccount, Role


@dataclass(frozen=True)
class DemoClient:
    login: str
    first_name: str
    last_name: str
    company_id: str
    company_title: str
    role: Role


DEMO_CLIENTS = (
    DemoClient("fashion", "Анна", "Белова", "U_1595", "Сеть магазинов одежды", Role.CFO),
    DemoClient("pharma", "Игорь", "Смирнов", "U_257705", "Фармацевтическое производство", Role.CEO),
    DemoClient("gold", "Олег", "Ким", "U_137377", "Золотодобывающая компания", Role.PROCUREMENT),
    DemoClient("bakery", "Марина", "Орлова", "U_75026", "Хлебозавод", Role.ACCOUNTANT),
    DemoClient(
        "machinery", "Дмитрий", "Волков", "U_213930", "Завод горного оборудования", Role.ENGINEER
    ),
    DemoClient(
        "it", "Алексей", "Морозов", "U_47388", "Разработчик программного обеспечения", Role.CEO
    ),
)


def create_demo_clients(password: str) -> list[ClientAccount]:
    """Создаёт демо-клиентов или обновляет их. Пароль у всех один — его знает команда."""
    users = get_user_model()
    accounts = []
    with transaction.atomic():
        for demo in DEMO_CLIENTS:
            user, _ = users.objects.get_or_create(username=demo.login)
            user.first_name, user.last_name = demo.first_name, demo.last_name
            user.set_password(password)
            user.save()
            account, _ = ClientAccount.objects.update_or_create(
                user=user,
                defaults={
                    "company_id": demo.company_id,
                    "company_title": demo.company_title,
                    "role": demo.role,
                    "is_demo": True,
                },
            )
            accounts.append(account)
    return accounts
