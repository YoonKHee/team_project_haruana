from django.contrib import admin

from .models import Child, GrowthMeasurement


@admin.register(Child)
class ChildAdmin(admin.ModelAdmin):
    list_display = ('child_id', 'name', 'member', 'birth_date', 'gender')
    list_select_related = ('member',)


@admin.register(GrowthMeasurement)
class GrowthMeasurementAdmin(admin.ModelAdmin):
    list_display = ('growth_id', 'child', 'measured_date', 'height_cm', 'weight_kg', 'head_cm')
    list_select_related = ('child',)
    ordering = ('-measured_date', '-growth_id')
