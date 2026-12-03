from django.urls import path
from rest_framework.routers import DefaultRouter

from .covers import cover_view

from .views import AdminLibraryViewSet, LibraryPurchaseViewSet, LibraryViewSet

router = DefaultRouter()
router.register(r'achats', LibraryPurchaseViewSet, basename='library-purchase')
router.register(r'admin', AdminLibraryViewSet, basename='library-admin')
router.register(r'', LibraryViewSet, basename='library')

urlpatterns = [path('couverture/<str:token>/', cover_view, name='library-cover'), *router.urls]
