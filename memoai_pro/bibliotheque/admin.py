from django.contrib import admin

from .models import LibraryItem, LibraryPurchase


@admin.register(LibraryItem)
class LibraryItemAdmin(admin.ModelAdmin):
    list_display = ['title', 'price', 'file_name', 'size', 'is_ready', 'is_published', 'created_at']
    list_editable = ['price', 'is_published']
    readonly_fields = ['file_name', 'content_type', 'size', 'chunk_count', 'sha256', 'is_ready', 'created_by']


@admin.register(LibraryPurchase)
class LibraryPurchaseAdmin(admin.ModelAdmin):
    list_display = ['user', 'item', 'status', 'amount', 'operator', 'created_at', 'paid_at']
    list_filter = ['status', 'operator']
    search_fields = ['user__email', 'transaction_reference', 'checkout_session_id']
    readonly_fields = [f.name for f in LibraryPurchase._meta.fields]
