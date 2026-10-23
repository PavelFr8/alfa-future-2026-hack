"""Заведение клиента: пользователь для входа плюс его компания и роль."""

from django.contrib.auth import get_user_model

from .models import ClientAccount, Role


class StaffLogin(ValueError):
    """Логин уже занят сотрудником банка: клиентом его не делаем и пароль не трогаем."""


def save_client(
    *,
    login: str,
    company_id: str,
    company_title: str,
    role: Role,
    password: str,
    first_name: str = "",
    last_name: str = "",
    is_demo: bool = False,
) -> ClientAccount:
    """Создаёт клиента или обновляет того, у кого уже этот логин."""
    user, _ = get_user_model().objects.get_or_create(username=login)
    if user.is_staff:
        raise StaffLogin(f"Логин {login} принадлежит сотруднику банка")
    user.first_name, user.last_name = first_name, last_name
    user.set_password(password)
    user.save()
    account, _ = ClientAccount.objects.update_or_create(
        user=user,
        defaults={
            "company_id": company_id,
            "company_title": company_title,
            "role": role,
            "is_demo": is_demo,
        },
    )
    return account
