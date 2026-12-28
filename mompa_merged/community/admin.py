from django.contrib import admin
from .models import BabyObservation, CommunityComment, CommunityPost

# 관리자 화면에 커뮤니티 게시글 등록
admin.site.register(CommunityPost)

# 관리자 화면에 게시글 댓글 등록
admin.site.register(CommunityComment)

# 관리자 화면에 아기 상태 관찰 메모 등록
admin.site.register(BabyObservation)  