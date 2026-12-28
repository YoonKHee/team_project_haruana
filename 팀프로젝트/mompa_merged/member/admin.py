from django.contrib import admin
from django import forms
from member.models import Member


class MemberAdminForm(forms.ModelForm):
    class Meta:
        model = Member
        fields = '__all__'

        labels = {
            'signup_type': 'Signup type (가입 유형)',
            'terms_agreed': 'Terms agreed (이용약관 동의)',
            'age_confirmed': 'Age confirmed (만 14세 이상 확인)',
            'notify_agreed': 'Notify agreed (일반 알림 수신 동의)',
            'marketing_agreed': 'Marketing agreed (마케팅 수신 동의)',
            'identity_verified': 'Identity verified (본인인증 여부)',
            'identity_verified_at': 'Identity verified at (본인인증 일시)',
            'is_active': 'Is active (계정 활성 여부)',
        }


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    form = MemberAdminForm