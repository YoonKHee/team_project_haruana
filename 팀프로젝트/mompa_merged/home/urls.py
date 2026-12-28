from django.urls import path
from . import views

app_name = 'home'

urlpatterns = [
    path('', views.index, name='index'),
    path('home/<uuid:member_id>/', views.Member_id, name='Member_id'),
]
