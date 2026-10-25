import secrets

from django.core.management.base import BaseCommand, CommandError

from apps.companies.services import get_profile

from ...clients import StaffLogin, save_client
from ...models import Role


class Command(BaseCommand):
    help = (
        "Заводит клиента для любой компании из данных кейса. Пароль генерируется "
        "и печатается один раз; повторный запуск для того же логина выдаёт новый."
    )

    def add_arguments(self, parser):
        parser.add_argument("login")
        parser.add_argument("--company", required=True, help="id компании, например U_75778")
        parser.add_argument("--role", required=True, choices=Role.values)
        parser.add_argument("--title", help="название для показа; по умолчанию — вид деятельности")
        parser.add_argument("--name", default="", help="имя и фамилия клиента")

    def handle(self, login, company, role, title, name, **options):
        profile = get_profile(company)
        if profile is None:
            raise CommandError(f"Компании {company} нет в загруженных данных.")
        first_name, _, last_name = name.partition(" ")
        # В командной строке пароль остался бы в истории оболочки, поэтому его генерируем.
        password = secrets.token_urlsafe(12)
        try:
            account = save_client(
                login=login,
                company_id=company,
                company_title=title or profile.okved_name,
                role=role,
                password=password,
                first_name=first_name,
                last_name=last_name,
            )
        except StaffLogin as error:
            raise CommandError(f"{error}: это сотрудник, клиентом его не делаем.") from None
        self.stdout.write(f"{login}: {account.company_title}, {account.get_role_display()}")
        self.stdout.write(f"Пароль (показывается один раз): {password}")
