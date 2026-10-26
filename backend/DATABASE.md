# Структура базы данных

Схемы построены по текущим `models.py`: 24 прикладные таблицы и стандартный `auth_user`.
Это схема репозитория, а не результат инспекции работающей БД. Для соответствия базы
необходимо применять миграции. Таблицы сессий, прав, групп, журнала админки и истории
миграций Django опущены; у `User` показаны основные поля.

## Все связи

![Все внешние ключи приложения](../assets/diagrams/database-overview.svg)

[Открыть общую ER-схему](../assets/diagrams/database-overview.svg). На общей схеме оставлены ключи и основные
поля. Ниже — все физические поля прикладных моделей и составные ограничения уникальности.
`?` означает возможность NULL, а не пустую строку. Линии показывают реальные FK;
кратность возле таблицы — число её записей для одной записи на другом конце.
Типы подписаны сокращённо. CASCADE, SET_NULL и PROTECT обозначают `on_delete` Django;
это правила удаления через ORM, а не утверждение о SQL `ON DELETE CASCADE`.

## Пользователи и результаты

![Пользователи, сводки и оценки](../assets/diagrams/database-clients.svg)

[Открыть крупнее](../assets/diagrams/database-clients.svg).

`ClientAccount.user` — связь один к одному. `Summary` сохраняет компанию и роль на момент
запроса. Удаление `Run` обнуляет `Message.run_id`; остальные связи этого раздела используют
CASCADE. Оценка клиента относится к сводке или конкретному сообщению; это обеспечивают
два условных ограничения уникальности. Автор экспертной оценки — `User`.

## Компании, исходники и платежи

![Срезы и платежные данные](../assets/diagrams/database-datasets.svg)

[Открыть крупнее](../assets/diagrams/database-datasets.svg).

`DatasetState.active_id` — nullable FK с PROTECT: активный срез нельзя удалить.
`SourceFile` хранит имя и хеш исходника. Строки исходных файлов и рассчитанные показатели
привязаны к версии данных. Остальные FK этой части используют CASCADE.

**Идентификатор компании не всегда внешний ключ.** `ClientAccount.company_id`,
`BankLogin.company_id`, `Summary.company_id`, идентификаторы плательщика и получателя,
а также поля компаний в витринах — строки. Они сопоставляются кодом в контексте среза.
`Counterparty.company_id` — настоящий FK; `Counterparty.counterparty_id` — строка.
`PersonLink` описывает наблюдаемую связь человека с компанией, а не установленное владение.

При активном срезе `get_profile()` использует `RegistryEntry`, `RawCompany`, `CompanyStats`,
`SectorExposure` и платежные наблюдения. Без среза профиль читается из `Company` и `Counterparty`.

## Новости

![Статьи, темы и журнал парсера](../assets/diagrams/database-news.svg)

[Открыть крупнее](../assets/diagrams/database-news.svg).

`ArticleTopic` связывает статьи с темами. `cluster_id` объединяет заметки об одном событии,
но отдельной таблицы событий нет. `ToolCall.result_ids`, `Message.sources` и ссылки внутри
`Summary.result` хранятся в JSON и не обеспечиваются внешними ключами к статьям.
PDF, TXT, модели поиска и `index.npz` находятся на диске, а не в таблицах PostgreSQL.

## Исходники

- [Учётные записи](apps/accounts/models.py), [сводки](apps/summaries/models.py), [оценки экспертов](apps/quality/models.py).
- [Датасеты](apps/datasets/models.py), [платежи](apps/payments/models.py), [компании](apps/companies/models.py).
- [Новости](apps/news/models.py), [выбор источника профиля](apps/companies/services.py).
