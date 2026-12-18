
from django.urls import path,include
from . import views

app_name='test'

urlpatterns = [
    path('test2/', views.test2,name='test2'),
]
