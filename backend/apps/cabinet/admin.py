from django.conf import settings
from django.contrib import admin

admin.site.site_header = "Анализ бизнеса"
admin.site.site_title = "Анализ бизнеса"
admin.site.index_title = "Кабинет сотрудника банка"
# На главной — плитки: проверка по кейсу, мониторинг, клиенты, демо-банк.
admin.site.index_template = "cabinet/index.html"
# «Открыть сайт» ведёт в модуль, даже если админка на своём поддомене.
admin.site.site_url = settings.PUBLIC_URL + "/"
