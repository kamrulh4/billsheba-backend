from django.urls import path

from customer.views.payment import (
    MonthlyCollectionList,
    PaymentDetail,
    PaymentReceipt,
    PaymentsExport,
    PaymentsList,
    RenewalList,
)

urlpatterns = [
    path("", PaymentsList.as_view(), name="payment-list"),
    path("/renewals", RenewalList.as_view(), name="payment-renewals"),
    path("/export", PaymentsExport.as_view(), name="payments-export"),
    path("/<uuid:uid>/receipt", PaymentReceipt.as_view(), name="payment-receipt"),
    path("/<str:uid>", PaymentDetail.as_view(), name="payment-detail"),
    path("/monthly/collections", MonthlyCollectionList.as_view(), name="monthly-collections"),

]
