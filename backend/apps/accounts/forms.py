"""Заведение клиента из админки — то же, что команда create_client, но без консоли."""

from django import forms
from django.contrib.auth import get_user_model, password_validation

from apps.companies.services import get_profile

from .models import ClientAccount, Role


class ClientCreationForm(forms.ModelForm):
    login = forms.CharField(label="Логин", max_length=150)
    password = forms.CharField(
        label="Пароль",
        # Пароль задаёт сотрудник и сразу передаёт клиенту, поэтому его видно при вводе.
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
        help_text="Не короче 8 символов и не из простых.",
    )
    first_name = forms.CharField(label="Имя", max_length=150, required=False)
    last_name = forms.CharField(label="Фамилия", max_length=150, required=False)

    class Meta:
        model = ClientAccount
        fields = ["company_id", "company_title", "role"]
        help_texts = {
            "company_id": "Например, U_75778. Найти компанию можно в разделе «Компании».",
            "company_title": "Пусто — вид деятельности компании.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["company_title"].required = False
        self.fields["role"].choices = [("", "Выберите роль"), *Role.choices]
        self.order_fields(["login", "password", "first_name", "last_name"])

    def clean_login(self) -> str:
        login = self.cleaned_data["login"].strip()
        if get_user_model().objects.filter(username=login).exists():
            raise forms.ValidationError("Этот логин уже занят.")
        return login

    def clean_company_id(self) -> str:
        company_id = self.cleaned_data["company_id"].strip()
        self.profile = get_profile(company_id)
        if self.profile is None:
            raise forms.ValidationError(f"Компании {company_id} нет в загруженных данных.")
        return company_id

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("company_id") and not cleaned.get("company_title"):
            cleaned["company_title"] = self.profile.okved_name
            self.instance.company_title = self.profile.okved_name
        if cleaned.get("login") and cleaned.get("password"):
            user = get_user_model()(username=cleaned["login"])
            try:
                password_validation.validate_password(cleaned["password"], user)
            except forms.ValidationError as error:
                self.add_error("password", error)
        return cleaned

    def create_user(self):
        data = self.cleaned_data
        return get_user_model().objects.create_user(
            data["login"],
            password=data["password"],
            first_name=data["first_name"],
            last_name=data["last_name"],
        )
