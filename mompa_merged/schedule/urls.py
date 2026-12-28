from django.urls import path
from . import views

app_name = 'schedule'

urlpatterns = [
    path('child_schedule', views.child_schedule, name='child_schedule'),
    path('schedule_complete/', views.schedule_complete, name='schedule_complete'),
]