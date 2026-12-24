# ※ 이소윤 님 member 앱 models.py 복사본 (12/24 · album · allergy 표 연결용) — 고치지 않기
#   팀 저장소에 합칠 때는 이 폴더 대신 이소윤 님 원본을 씀
from django.db import models
import uuid

# Create your models here.

# 회원 member 테이블
class Member(models.Model):
    SIGNUP_TYPES = [('mother', '엄마'), ('father', '아빠'), ('family', '기타 가족')]
    member_id = models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False) #회원 고유 식별자
    email = models.EmailField(max_length=254, unique=True)  #로그인 이메일 (현재 변경 불가)
    password = models.CharField(max_length=128)     #비밀번호
    nickname = models.CharField(max_length=50, unique=True)      #회원 닉네임(중복비허용)
    signup_type = models.CharField(max_length=10, choices=SIGNUP_TYPES, null=False)

    terms_agreed = models.BooleanField(default=False)           #서비스 이용약관 동의 여부
    age_confirmed = models.BooleanField(default=False)          #만 14세 이상 자기확인 여부
    notify_agreed = models.BooleanField(default=False)          #일반 서비스 알림 수신 설정
    marketing_agreed = models.BooleanField(default=False)       #광고성 정보 수신 동의 여부

    identity_verified = models.BooleanField(default=False)                  #실제 본인인증 완료 여부
    identity_verified_at = models.DateTimeField(null=True, blank=True)      #본인인증 완료 일시

    is_active = models.BooleanField(default=True)               #계정 활성 여부

    created_at = models.DateTimeField(auto_now_add=True)        #가입일시
    updated_at = models.DateTimeField(auto_now=True)            #회원정보 수정 일시

    class Meta:
        db_table = 'member'                 #실제 DB테이블 이름
        # DB에 직접 저장할 때도 빈 문자열과 미지정 유형을 차단합니다.
        constraints = [
            models.CheckConstraint(
                condition=models.Q(signup_type__in=['mother', 'father', 'family']),
                name='member_signup_type_valid',
            ),
        ]
        verbose_name_plural = '회원정보'     #Admin 메뉴의 이름

    def __str__(self):
        return f'{self.member_id}, {self.nickname}'
