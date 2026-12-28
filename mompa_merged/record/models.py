from django.db import models
from child.models import Child   # 통합(임시 · 12/28): testprofile.TestChild → 공통 아이 표



# Create your models here.

#수면 기록 테이블
class SleepRecord(models.Model):
    # 수면 기록 번호(PK)
    sleep_id = models.BigAutoField(primary_key=True)

    #아이 번호(FK)
    child = models.ForeignKey(Child,on_delete=models.PROTECT)
    #아이프로필 모델을 만든 후 추가예정

    #수면 시작시간
    start_at = models.DateTimeField()
    #수면 종료시간
    end_at = models.DateTimeField(null=True,blank=True)
    #기록방법
    source = models.CharField(
        max_length=10,
        default='manual',
        choices=[
            ('manual','직접 입력'),
            ('timer','실시간 기록'),
        ]
    )
    # 메모
    memo = models.TextField(blank=True,default='')
    #기록 생성시간
    created_at = models.DateTimeField(auto_now_add=True)
    #기록 수정시간
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.sleep_id},{self.start_at},{self.end_at},{self.source},'
# ----------------------------------------------------------------------------------------
# ----------------------------------------------------------------------------------------

class FeedingRecord(models.Model):
    # 수유기록번호(PK)
    feed_id = models.BigAutoField(primary_key=True)

    #아이 번호 (FK)
    child = models.ForeignKey(Child,on_delete=models.PROTECT)

    #아이프로필 모델을 만든 후 추가 예정

    # 수유 시작시간
    start_at = models.DateTimeField()
    # 수유 종료시간
    end_at = models.DateTimeField(null=True,blank=True)

    #수유방법
    method = models.CharField(
        max_length=10,
        choices=[
            ('breast','모유'),
            ('formula','분유'),
        ],
        null=True,
        blank=True
    )
    # 분유 단백질 원료
    protein_base = models.CharField(
        max_length=20,
        choices=[
            ('cow','우유 기반'),
            ('goat','산양유 기반'),
            ('soy','대두 기반'),
            ('rice','쌀 기반'),
            ('amino','아미노산 기반'),
            ('other','기타'),
            ('unknown','잘 모르겠어요.'),
        ],
        null=True,
        blank=True
    )
    # 수유량 (ml)
    amount_ml = models.PositiveBigIntegerField(null=True,blank=True)

    # 기록방법 
    source = models.CharField(
        max_length=10,
        choices=[
            ('manual','직접 입력'),
            ('timer','실시간 기록')
        ],
        default = 'manual'
    )
    # 수유 기록 진행 상태
    status = models.CharField(
        max_length=10,
        choices=[
            ('running','수유 중'),
            ('pending','상세정보 입력 대기 '),
            ('completed','기록 완료')
            ],
            default='completed'
    )
    #메모
    memo = models.TextField(blank=True,default='')
    #기록 생성시간
    created_at = models.DateTimeField(auto_now_add=True)
    #기록 수정시간
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.feed_id},{self.method},{self.protein_base},{self.amount_ml},'
#--------------------------------------------------------------------------------- ----------------------------------
#--------------------------------------------------------------------------------- ----------------------------------

#대소변 기록 테이블
class DiaperRecord(models.Model):
    # 기저귀 기록번호 (PK)
    diaper_id = models.BigAutoField(primary_key=True)

    #아이 번호 (FK)
    child = models.ForeignKey(Child,on_delete=models.PROTECT)
    
    
    #대소변 기록시간
    record_at = models.DateTimeField()

    #배변 유형
    diaper_type = models.CharField(
        max_length=10,
        choices=[
            ('urine','소변'),
            ('stool','대변'),
            ('both','소변+대변'),
        ]
    )

    # 대변색상
    stool_color = models.CharField(
        max_length=10,
        choices=[
            ('yellow','노란색'),
            ('brown','갈색'),
            ('green','초록색'),
            ('black','검은색'),
            ('red','붉은색'),
            ('white','흰색'),
        ],
        null=True,
        blank=True
    )
    # 기록 생성시간
    created_at = models.DateTimeField(auto_now_add=True)

    # 기록 수정시간
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.diaper_id},{self.record_at},{self.diaper_type},{self.stool_color},'