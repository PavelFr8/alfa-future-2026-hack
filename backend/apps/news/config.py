from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings


@dataclass(frozen=True)
class ParserSettings:
    topic_ttl: timedelta = timedelta(hours=1)
    window_days: int = 30
    search_budget_seconds: float = 8.0
    source_window_days: int = 10
    http_timeout_seconds: float = 15.0
    enrich_top_n: int = 10
    warmup_enabled: bool = False
    timezone: ZoneInfo = ZoneInfo("Europe/Moscow")
    retention_days: int = 90
    # Сколько тема может «висеть» в обновлении, прежде чем её подхватит другой процесс.
    # С запасом: тема из нескольких запросов при медленном источнике грузится минуты.
    refresh_lease: timedelta = timedelta(minutes=10)


def load_parser_settings() -> ParserSettings:
    news = settings.NEWS
    return ParserSettings(
        topic_ttl=timedelta(minutes=news["TOPIC_TTL_MINUTES"]),
        window_days=news["WINDOW_DAYS"],
        search_budget_seconds=news["SEARCH_BUDGET_SECONDS"],
        source_window_days=news["SOURCE_WINDOW_DAYS"],
        http_timeout_seconds=news["HTTP_TIMEOUT_SECONDS"],
        enrich_top_n=news["ENRICH_TOP_N"],
        warmup_enabled=news["WARMUP_ENABLED"],
        timezone=ZoneInfo(news["TIMEZONE"]),
        retention_days=news["RETENTION_DAYS"],
    )
