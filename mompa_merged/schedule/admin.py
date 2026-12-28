from django.contrib import admin
from schedule.models import ScheduleRule,ChildSchedule

# Register your models here.

# 1. 공통 건강 일정 기준
admin.site.register(ScheduleRule)

# 2. 아이별 일정 완료 기록
admin.site.register(ChildSchedule)
