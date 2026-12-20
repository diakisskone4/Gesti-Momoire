from django.contrib import admin

from .models import Subscription, SubscriptionPlan


@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(admin.ModelAdmin):
    list_display = ('name', 'duration_days', 'price', 'promo_price', 'promo_until', 'is_active', 'order')


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ('user', 'plan', 'status', 'amount', 'starts_at', 'expires_at', 'created_at')
    list_filter = ('status', 'plan')
    search_fields = ('user__email', 'transaction_reference')
