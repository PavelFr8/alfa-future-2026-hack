from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from ...staff import EXPERT_GROUP, ClientLogin, save_expert


class Command(BaseCommand):
    help = (
        "Создаёт или обновляет учётку жюри в админке: группа «Эксперты банка», без удаления. "
        "Логин и пароль — из JURY_LOGIN и JURY_PASSWORD."
    )

    def handle(self, *args, **options):
        if not settings.JURY_PASSWORD:
            self.stdout.write("JURY_PASSWORD не задан — учётка жюри не создана.")
            return
        try:
            user = save_expert(settings.JURY_LOGIN, settings.JURY_PASSWORD)
        except ClientLogin as error:
            raise CommandError(f"{error}: выберите другой JURY_LOGIN.") from None
        self.stdout.write(f"{user.username}: {EXPERT_GROUP}")
