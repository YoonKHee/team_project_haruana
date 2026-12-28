from django.urls import path
from . import views  


app_name = 'community'
urlpatterns = [   
    # /community/ 주소로 들어왔을 때 커뮤니티 화면을 띄우는 코드     
    path('', views.community, name='community'),

    # 게시글 작성 및 상세보기
    path('write/', views.community_write, name='community_write'),
    path('post/<int:pk>/', views.community_post, name='community_post'),
    
    # 작성자가 자신의 게시글을 삭제하는 주소
    # 주소에서 글 번호 전달. 작성자 확인은 views.py에서 다시 수행
    path('post/<int:pk>/delete/', views.community_post_delete,name='community_post_delete'),
    
    # 게시글 번호를 전달하여 작성자 본인의 게시글 수정 화면으로 연결
    path('post/<int:pk>/edit/', views.community_edit, name='community_edit'),
    
    # 현재 게시글에 달린 본인 댓글 한 건 삭제 
    # pk는 게시글 번호, comment_id는 삭제할 댓글 번호
    path('post/<int:pk>/comment/<int:comment_id>/delete/', views.community_comment_delete, name='community_comment_delete'),
    
    # 커뮤니티 오른쪽 메뉴 5개
    path('status/', views.care_status, name='care_status'),
    path('development/', views.care_development, name='care_development'),
    path('support/', views.care_support, name='care_support'),
    path('clinics/', views.care_clinics, name='care_clinics'),
    path('ai-counsel/', views.ai_counsel, name='ai_counsel'),
    path('ai-counsel/chat/', views.ai_counsel_chat, name='ai_counsel_chat'),

    # 본인이 쓴 육아 일기 상세보기
    path('status/<int:note_id>/', views.care_status_detail, name='care_status_detail'),
    # 본인이 쓴 한 줄 육아일기 삭제
    path('status/<int:note_id>/delete/', views.care_status_delete,name='care_status_delete'),

]