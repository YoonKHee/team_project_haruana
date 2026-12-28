from django.contrib import admin
from record.models import SleepRecord,FeedingRecord,DiaperRecord

# 수면 기록 관리자 설정

class SleepRecordAdmin(admin.ModelAdmin):
    list_display = (
        'sleep_id',
        'child',
        'start_at',
        'end_at',
        'source',
    )
# 수유 기록 관리자 설정
class FeedingRecordAdmin(admin.ModelAdmin):

    list_display = (
        'feed_id',
        'child',
        'start_at',
        'end_at',
        'method',
        'protein_base',
        'amount_ml',
        'source',
        'status',
    )

# 기저귀 기록 관리자 설정
class DiaperRecordAdmin(admin.ModelAdmin):
    list_display = (
        'diaper_id',
        'child',
        'record_at',
        'diaper_type',
        'stool_color',
    )



#수면 기록 등록
admin.site.register(SleepRecord, SleepRecordAdmin)
#수유 기록 등록
admin.site.register(FeedingRecord, FeedingRecordAdmin)
#기저귀 기록 등록
admin.site.register(DiaperRecord, DiaperRecordAdmin)