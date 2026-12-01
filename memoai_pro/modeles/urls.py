from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import MemoirTemplateViewSet, PaymentOptionsView, ProjectCoverView, TemplatePurchaseViewSet, bpay_webhook

router = DefaultRouter()
router.register(r'achats', TemplatePurchaseViewSet, basename='template-purchase')
router.register(r'', MemoirTemplateViewSet, basename='memoir-template')

urlpatterns = [
    path('paiement/', PaymentOptionsView.as_view(), name='payment-options'),
    path('webhook/bpay/<str:secret>/', bpay_webhook, name='bpay-webhook'),
    path('projects/<int:project_id>/cover/', ProjectCoverView.as_view(), name='project-cover'),
    *router.urls,
]
