from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics
from rest_framework.pagination import LimitOffsetPagination

from .domain import LARGE_BUSINESS_REVENUE
from .models import Company
from .serializers import CompanyDetailSerializer, CompanySerializer


class CompanyPagination(LimitOffsetPagination):
    default_limit = 20
    max_limit = 100


@extend_schema(
    parameters=[
        OpenApiParameter("q", str, description="Поиск по id компании, коду или названию ОКВЭД."),
        OpenApiParameter("large_only", bool, description="Только крупный бизнес (от 15 млрд)."),
    ]
)
class CompanyListView(generics.ListAPIView):
    serializer_class = CompanySerializer
    pagination_class = CompanyPagination

    def get_queryset(self):
        companies = Company.objects.all()
        if self.request.query_params.get("large_only") in ("true", "1"):
            companies = companies.filter(revenue__gte=LARGE_BUSINESS_REVENUE)
        query = self.request.query_params.get("q", "").strip()[:100]
        if query:
            companies = companies.filter(
                Q(id__iexact=query)
                | Q(okved_code__startswith=query)
                | Q(okved_name__icontains=query)
            )
        return companies


class CompanyDetailView(generics.RetrieveAPIView):
    queryset = Company.objects.prefetch_related("counterparties")
    serializer_class = CompanyDetailSerializer
    lookup_url_kwarg = "company_id"
