from django.urls import path
from . import views

app_name = 'child'

urlpatterns = [
    path('child_register/', views.child_register, name='child_register'),
    path('child_update/<int:child_id>/', views.child_update, name='child_update'),
]
