from rest_framework.routers import DefaultRouter

from .views import AdminLibraryViewSet, LibraryPurchaseViewSet, LibraryViewSet

router = DefaultRouter()
router.register(r'achats', LibraryPurchaseViewSet, basename='library-purchase')
router.register(r'admin', AdminLibraryViewSet, basename='library-admin')
router.register(r'', LibraryViewSet, basename='library')

urlpatterns = router.urls
