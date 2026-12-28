from django import forms

from .models import Child, GrowthMeasurement


class ChildForm(forms.ModelForm):
    class Meta:
        model = Child
        # 등록 회원은 화면에서 받지 않고 로그인 세션으로 지정합니다.
        fields = ['name', 'birth_date', 'gender', 'photo']
        widgets = {
            'birth_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        }


class InitialGrowthForm(forms.ModelForm):
    class Meta:
        model = GrowthMeasurement
        fields = ['measured_date', 'height_cm', 'weight_kg', 'head_cm']
        widgets = {
            'measured_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        }
