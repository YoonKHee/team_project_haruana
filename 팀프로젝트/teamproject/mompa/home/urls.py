from django.urls import path
from . import views

app_name = 'home'

urlpatterns = [
    path('', views.index, name='index'),
    path('demo/no-child/', views.demo_no_child, name='demo_no_child'),
    path('demo/with-child/', views.demo_with_child, name='demo_with_child'),
]
