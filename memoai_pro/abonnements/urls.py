from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import AdminSubscriptionPlanViewSet, MySubscriptionView, SubscriptionPaymentViewSet, SubscriptionPlanViewSet

router = DefaultRouter()
router.register(r'formules', SubscriptionPlanViewSet, basename='subscription-plan')
router.register(r'paiements', SubscriptionPaymentViewSet, basename='subscription-payment')
router.register(r'admin/formules', AdminSubscriptionPlanViewSet, basename='admin-subscription-plan')

urlpatterns = [path('mon-abonnement/', MySubscriptionView.as_view(), name='my-subscription'), *router.urls]
