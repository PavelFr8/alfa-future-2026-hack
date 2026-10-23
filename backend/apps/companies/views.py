from django.db.models import OuterRef, Q, Subquery
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics
from rest_framework.pagination import LimitOffsetPagination

from .domain import LARGE_BUSINESS_REVENUE
from .models import Company
from .serializers import CompanyContextSerializer, CompanyDetailSerializer, CompanySerializer


def with_group_status(queryset):
    from apps.datasets.context import active_snapshot
    from apps.payments.models import CompanyStats

    snapshot = active_snapshot()
    if snapshot:
        stats = CompanyStats.objects.filter(snapshot=snapshot, company_id=OuterRef("pk"))
        queryset = queryset.annotate(group_status=Subquery(stats.values("group_status")[:1]))
    return queryset, snapshot


class CompanyPagination(LimitOffsetPagination):
    default_limit = 20
    max_limit = 100


@extend_schema(
    parameters=[
        OpenApiParameter("q", str, description="Поиск по id компании, коду или названию ОКВЭД."),
        OpenApiParameter(
            "large_only",
            bool,
            description=(
                "Участники подтверждённых крупных групп; без среза — компании с выручкой >15 млрд."
            ),
        ),
    ]
)
class CompanyListView(generics.ListAPIView):
    serializer_class = CompanySerializer
    pagination_class = CompanyPagination

    def get_queryset(self):
        companies, snapshot = with_group_status(Company.objects.all())
        if self.request.query_params.get("large_only") in ("true", "1"):
            companies = (
                companies.filter(group_status="confirmed_large")
                if snapshot
                else companies.filter(revenue__gt=LARGE_BUSINESS_REVENUE)
            )
        query = self.request.query_params.get("q", "").strip()[:100]
        if query:
            companies = companies.filter(
                Q(id__iexact=query)
                | Q(okved_code__startswith=query)
                | Q(okved_name__icontains=query)
            )
        return companies


class CompanyContextView(generics.GenericAPIView):
    serializer_class = CompanyContextSerializer

    def get(self, request, company_id):
        from rest_framework.exceptions import NotFound
        from rest_framework.response import Response

        from apps.datasets.context import get_company_context

        try:
            return Response(self.get_serializer(get_company_context(company_id)).data)
        except ValueError as error:
            raise NotFound(str(error)) from None


class CompanyDetailView(generics.RetrieveAPIView):
    serializer_class = CompanyDetailSerializer

    def get_queryset(self):
        return with_group_status(Company.objects.prefetch_related("counterparties"))[0]

    lookup_url_kwarg = "company_id"
