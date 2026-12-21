# from django.core.validators import MaxValueValidator
# from django.db import models
# import uuid


# # ══════════════════════════════════════════════
# # 재료 사전 — 알레르기 재료 26가지 목록
# # 예) 알류, 우유, 땅콩 …   (allergen_seed.csv 에서 한 번에 넣음)
# # ══════════════════════════════════════════════
# class Allergen(models.Model):
#     name_ko = models.CharField(max_length=30, unique=True)   # 이름          예) 알류
#     name_en = models.CharField(max_length=50, blank=True)    # 영어 이름     예) Egg
#     synonyms = models.CharField(max_length=200, blank=True)  # 다른 이름     예) 달걀|계란|난류
#     category = models.CharField(max_length=20, blank=True)   # 종류          예) 동물
#     is_label_target = models.BooleanField(default=True)      # 식품 포장에 표시해야 하는 재료인지
#     sort_order = models.PositiveSmallIntegerField(default=0) # 화면에 보여 줄 순서

#     class Meta:
#         db_table = 'allergen'
#         ordering = ['sort_order', 'name_ko']

#     def __str__(self):
#         return self.name_ko


# # ══════════════════════════════════════════════
# # 증상 목록 — B05에서 고르는 증상 칩
# # 예) 두드러기, 토했어요, 숨쉬기 힘들어해요   (symptom_seed.csv 에서 한 번에 넣음)
# # 119 안내: 위험 증상 하나 OR 계통 2개 이상 (정해 둔 규칙, AI 판단 아님)
# # ══════════════════════════════════════════════
# class Symptom(models.Model):
#     code = models.SlugField(max_length=20, unique=True)      # 영어 코드     예) hives
#     group = models.CharField(max_length=10)                  # 계통 코드     예) skin
#     group_name = models.CharField(max_length=20)             # 계통 이름     예) 피부 · 점막
#     official = models.CharField(max_length=30)               # 의학 용어     예) 두드러기 (진료 요약에 씀)
#     label = models.CharField(max_length=50)                  # 화면 문구     예) 몸을 긁거나 비벼요
#     is_emergency = models.BooleanField(default=False)        # True = 이것 하나만 골라도 119 안내
#     sort_order = models.PositiveSmallIntegerField(default=0) # 화면에 보여 줄 순서

#     class Meta:
#         db_table = 'symptom'
#         ordering = ['sort_order']

#     def __str__(self):
#         return self.label


# # ══════════════════════════════════════════════
# # 검사 1건 — 결과지 1장 (B02 올리기 · B03 확인 · B04 직접 입력)
# # 예) 2026.11.20 혈액 검사, 사진으로 올림
# # · 원본은 저장 안 함, 개인정보를 가린 사본만
# # · 지우면 휴지통으로(deleted_at), 30일 뒤 진짜 삭제
# # ══════════════════════════════════════════════
# class AllergyTest(models.Model):
#     class Source(models.TextChoices):           # 어떻게 넣었나
#         PHOTO = 'photo', '사진'
#         PDF = 'pdf', 'PDF'
#         MANUAL = 'manual', '직접 입력'

#     class Status(models.TextChoices):           # 지금 상태
#         READING = 'reading', '읽는 중'          # OCR 돌아가는 중
#         CHECK = 'check', '확인 필요'            # 부모가 B03에서 확인할 차례
#         DONE = 'done', '저장됨'
#         FAILED = 'failed', '읽기 실패'

#     public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # 주소에 쓰는 번호 예) /allergy/result/3f2a…/
#     child = models.ForeignKey(
#         'children.Child',                       # ← 팀원 앱 이름으로 바꾸기
#         on_delete=models.CASCADE,               # 아이 정보가 지워지면 검사도 지움
#         related_name='allergy_tests',           # child.allergy_tests.all()
#     )
#     created_by = models.ForeignKey(
#         'accounts.Member',                      # ← 팀원 앱 이름으로 바꾸기
#         on_delete=models.SET_NULL, null=True, blank=True,   # 올린 사람이 탈퇴해도 검사는 남김
#         related_name='+',                       # 회원 쪽에서 거꾸로 찾을 일 없음
#     )
#     test_date = models.DateField()                                       # 검사한 날   예) 2026-11-20
#     kind = models.CharField(max_length=20, default='혈액 검사')           # 검사 종류   예) 혈액 검사
#     source = models.CharField(max_length=10, choices=Source.choices)     # 넣은 방법   예) photo
#     masked_file = models.FileField(upload_to='allergy/test/', blank=True)  # 가린 사본 파일 (부모만 볼 수 있음)
#     status = models.CharField(max_length=10, choices=Status.choices, default=Status.READING)
#     created_at = models.DateTimeField(auto_now_add=True)                 # 올린 시각 (자동)
#     deleted_at = models.DateTimeField(null=True, blank=True)             # 비어 있음 = 보임 / 값 있음 = 휴지통

#     class Meta:
#         db_table = 'allergy_test'
#         ordering = ['-test_date', '-created_at']   # 최근 검사가 위로

#     def __str__(self):
#         return f'{self.test_date} {self.kind}'


# # ══════════════════════════════════════════════
# # 검사 결과 1줄 — 재료 하나의 수치
# # 예) 달걀흰자 5.12 kU/L → Class 3
# # Class 0~6, 2 이상이면 양성 (안내일 뿐 진단 아님)
# # ══════════════════════════════════════════════
# class AllergyResult(models.Model):
#     test = models.ForeignKey(
#         AllergyTest,
#         on_delete=models.CASCADE,               # 검사를 지우면 결과 줄도 같이 지움
#         related_name='results',                 # test.results.all()
#     )
#     allergen = models.ForeignKey(
#         Allergen,
#         on_delete=models.SET_NULL, null=True, blank=True,   # 사전에 없는 이름이면 비워 둠
#         related_name='+',
#     )
#     value_mark = models.CharField(max_length=1, blank=True)   # '<' 미만 · '>' 초과 · '' 보통
#     item_name = models.CharField(max_length=30)              # 결과지에 적힌 이름   예) 달걀흰자
#     value = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)  # 수치 kU/L  예) 5.12 (없으면 비움)
#     klass = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MaxValueValidator(6)]) (못 읽은 줄은 비움)
#     needs_check = models.BooleanField(default=False)         # True = 흐릿하게 읽혀서 부모가 꼭 봐야 함
#     edited = models.BooleanField(default=False)              # True = 부모가 고친 줄
#     check_reason = models.CharField(max_length=100, blank=True)   # 다시 봐야 하는 이유

#     class Meta:
#         db_table = 'allergy_result'

#     def __str__(self):
#         return f'{self.item_name} Class {self.klass}'


# # ══════════════════════════════════════════════
# # 반응 기록 1건 — 먹고 나서 생긴 반응 (B05)
# # 예) 12.18 땅콩버터 빵 → 30분 뒤 두드러기 · 구토
# # · 지우면 휴지통으로(deleted_at), 30일 뒤 사진까지 진짜 삭제
# # ══════════════════════════════════════════════
# class Reaction(models.Model):
#     public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # 주소에 쓰는 번호
#     child = models.ForeignKey(
#         'children.Child',                       # ← 팀원 앱 이름으로 바꾸기
#         on_delete=models.CASCADE,               # 아이 정보가 지워지면 반응 기록도 지움
#         related_name='reactions',               # child.reactions.all()
#     )
#     created_by = models.ForeignKey(
#         'accounts.Member',                      # ← 팀원 앱 이름으로 바꾸기
#         on_delete=models.SET_NULL, null=True, blank=True,   # 적은 사람이 탈퇴해도 기록은 남김
#         related_name='+',
#     )
#     allergen = models.ForeignKey(
#         Allergen,
#         on_delete=models.SET_NULL, null=True, blank=True,   # 사전 재료와 맞으면 연결 (예: 땅콩), 아니면 비움
#         related_name='+',
#     )
#     food_name = models.CharField(max_length=30)              # 먹은 음식      예) 땅콩버터 빵
#     is_new_food = models.BooleanField(default=False)         # True = 처음 먹어 본 음식
#     ate_at = models.DateTimeField(null=True, blank=True)     # 먹은 시각      (모르면 비움)
#     occurred_at = models.DateTimeField()                     # 반응 시각      예) 2026-12-18 11:20
#     symptoms = models.ManyToManyField(
#         Symptom,
#         db_table='reaction_symptom',            # 반응-증상 연결 표 (Django가 자동으로 만듦)
#         related_name='reactions',               # reaction.symptoms.all()
#     )
#     photo = models.ImageField(upload_to='allergy/reaction/', blank=True)   # 반응 사진 (GPS 지운 사본, 부모만)
#     memo = models.CharField(max_length=200, blank=True)      # 메모           예) 처음 먹어 봄
#     created_at = models.DateTimeField(auto_now_add=True)     # 적은 시각 (자동)
#     deleted_at = models.DateTimeField(null=True, blank=True) # 비어 있음 = 보임 / 값 있음 = 휴지통

#     class Meta:
#         db_table = 'reaction'
#         ordering = ['-occurred_at']             # 최근 반응이 위로

#     def __str__(self):
#         return f'{self.occurred_at:%m.%d} {self.food_name}'


# # ══════════════════════════════════════════════
# # 쉬는 재료 — 이유식에서 잠깐 빼는 재료 (B01 카드)
# # 예) 달걀흰자 · 검사 양성 · Class 3 · 11.20부터
# # · 검사 · 반응과 따로 저장 → 근거 기록을 지워도 쉬는 재료는 그대로 남음
# # · 이유 · 근거 값은 추가할 때 글자로 복사해 둠
# # ══════════════════════════════════════════════
# class ExcludedFood(models.Model):
#     class Reason(models.TextChoices):           # 왜 쉬나
#         TEST = 'test', '검사 양성'
#         REACTION = 'reaction', '반응 있음'
#         ETC = 'etc', '기타'

#     child = models.ForeignKey(
#         'children.Child',                       # ← 팀원 앱 이름으로 바꾸기
#         on_delete=models.CASCADE,
#         related_name='excluded_foods',          # child.excluded_foods.all()
#     )
#     created_by = models.ForeignKey(
#         'accounts.Member',                      # ← 팀원 앱 이름으로 바꾸기
#         on_delete=models.SET_NULL, null=True, blank=True,
#         related_name='+',
#     )
#     allergen = models.ForeignKey(
#         Allergen,
#         on_delete=models.SET_NULL, null=True, blank=True,   # 사전 재료와 맞으면 연결, 아니면 비움
#         related_name='+',
#     )
#     name = models.CharField(max_length=30)                   # 재료 이름      예) 달걀흰자
#     reason = models.CharField(max_length=10, choices=Reason.choices)   # 이유  예) test
#     detail = models.CharField(max_length=50, blank=True)     # 근거 값        예) Class 3 / 입 주변 발진
#     start_date = models.DateField()                          # 쉬기 시작한 날 예) 2026-11-20
#     end_date = models.DateField(null=True, blank=True)       # 비어 있음 = 지금 쉬는 중 / 값 있음 = 다시 먹기 시작
#     source_test = models.ForeignKey(
#         AllergyTest,
#         on_delete=models.SET_NULL, null=True, blank=True,   # 근거 검사 (지워지면 연결만 끊김)
#         related_name='+',
#     )
#     source_reaction = models.ForeignKey(
#         Reaction,
#         on_delete=models.SET_NULL, null=True, blank=True,   # 근거 반응 (지워지면 연결만 끊김)
#         related_name='+',
#     )
#     created_at = models.DateTimeField(auto_now_add=True)     # 추가한 시각 (자동)

#     class Meta:
#         db_table = 'excluded_food'
#         ordering = ['start_date']               # 먼저 쉰 재료가 앞으로

#     def __str__(self):
#         return self.name