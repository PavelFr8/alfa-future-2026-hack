"""Демо-клиенты: шесть компаний из датасета кейса из разных отраслей, роли — все пять."""

from dataclasses import dataclass

from django.db import transaction

from .clients import save_client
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
    with transaction.atomic():
        return [
            save_client(
                login=demo.login,
                company_id=demo.company_id,
                company_title=demo.company_title,
                role=demo.role,
                password=password,
                first_name=demo.first_name,
                last_name=demo.last_name,
                is_demo=True,
            )
            for demo in DEMO_CLIENTS
        ]
