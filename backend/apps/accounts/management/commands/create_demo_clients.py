from django.conf import settings
from django.core.management.base import BaseCommand

from ...demo import create_demo_clients


class Command(BaseCommand):
    help = "Создаёт или обновляет демо-клиентов. Пароль — из переменной DEMO_CLIENT_PASSWORD."

    def handle(self, *args, **options):
        password = settings.DEMO_CLIENT_PASSWORD
        if not password:
            self.stdout.write("DEMO_CLIENT_PASSWORD не задан — демо-клиенты не созданы.")
            return
        for account in create_demo_clients(password):
            self.stdout.write(
                f"{account.user.username}: {account.company_title}, {account.get_role_display()}"
            )
