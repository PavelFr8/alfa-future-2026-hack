from rest_framework.permissions import BasePermission


class IsClient(BasePermission):
    """Пускает только пользователей, привязанных к компании: без компании нечего анализировать."""

    message = "Учётная запись не привязана к компании."

    def has_permission(self, request, view) -> bool:
        return hasattr(request.user, "client")
