from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from rest_framework_simplejwt.views import TokenRefreshView

from apps.accounts import staff as staff_views
from apps.accounts import views as accounts
from apps.cash import views as cash
from apps.catalog import views as catalog
from apps.inventory import views as inventory
from apps.reports import views as reports
from apps.sales import views as sales
from apps.sync import views as sync

admin.site.site_header = "Taifa Back-office"
admin.site.site_title = "Taifa"

api = [
    path("health/", sync.health),
    path("devices/register/", accounts.device_register),
    path("devices/demo/", accounts.device_demo),
    path("auth/login/", accounts.password_login),
    path("auth/pin-login/", accounts.pin_login),
    path("auth/verify-pin/", accounts.verify_pin),
    path("auth/refresh/", TokenRefreshView.as_view()),
    path("auth/me/", accounts.me),
    path("staff/", staff_views.staff),
    path("staff/<uuid:pk>/", staff_views.staff_member),
    path("sync/push/", sync.push),
    path("sync/pull/", sync.pull),
    path("sync/alerts/", sync.alerts),
    path("catalog/options/", catalog.options),
    path("catalog/products/", catalog.products),
    path("catalog/products/<uuid:pk>/", catalog.product_remove),
    path("catalog/products/<uuid:pk>/restore/", catalog.product_restore),
    path("catalog/products/<uuid:pk>/stock-level/", catalog.stock_level),
    path("inventory/stock/", inventory.stock),
    path("inventory/movements/", inventory.movements),
    path("inventory/sessions/", inventory.sessions),
    path("inventory/sessions/<uuid:pk>/", inventory.session_detail),
    path("inventory/sessions/<uuid:pk>/submit/", inventory.session_submit),
    path("inventory/sessions/<uuid:pk>/review/", inventory.session_review),
    path("inventory/wastage/", inventory.wastage_list),
    path("inventory/wastage/<uuid:pk>/review/", inventory.wastage_review),
    path("cash/shifts/", cash.shift_list),
    path("cash/shifts/<uuid:pk>/", cash.shift_detail),
    path("cash/shifts/<uuid:pk>/review/", cash.shift_review),
    path("cash/shifts/<uuid:pk>/reopen/", cash.shift_reopen),
    path("sales/orders/", sales.order_list),
    path("sales/orders/<uuid:pk>/receipts/", sales.order_receipts),
    path("payments/mpesa/stk/", sales.mpesa_stk),
    path("payments/mpesa/status/<str:checkout_id>/", sales.mpesa_status),
    path("payments/mpesa/unmatched/", sales.mpesa_unmatched),
    path("payments/mpesa/callback/<str:secret>/", sales.mpesa_callback),
    path("payments/mpesa/c2b/validate/<str:secret>/", sales.mpesa_c2b_validate),
    path("payments/mpesa/c2b/confirm/<str:secret>/", sales.mpesa_c2b_confirm),
    path("reports/sales/", reports.sales_summary),
    path("reports/dashboard/", reports.dashboard),
    path("reports/analytics/", reports.analytics),
]

urlpatterns = [path("admin/", admin.site.urls), path("api/", include(api))]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
