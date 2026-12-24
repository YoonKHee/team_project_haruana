"""베스트 컷 '보고 싶은 순간' 목록 (12/24 · 화면 · views 에서도 씀 → opencv 같은 무거운 모듈을 불러오지 않음)

- 부모가 3개까지, 누른 순서대로 고름 → album/ml/detail.py weights_for 가 가중치로 바꿈
- 화면: A03-1 날짜별 보기 '베스트 고르는 기준' 모달 (스티커 보드)
"""

# 코드: {이름, 쓰는 세부 기준, 짧은 설명, 아이콘}
MOMENTS = {
    'smile':   ('웃는 얼굴', ('smile', 'calm'), '활짝 웃을 때'),
    'eye':     ('눈 맞춤', ('eyes_open', 'look_cam', 'frontal'), '카메라를 볼 때'),
    'feeling': ('생생한 표정', ('expressive',), '울고 놀랄 때도'),       # 우는 모습도 베스트가 될 수 있게
    'sleep':   ('자는 모습', ('sleeping',), '곤히 잘 때'),
    'grow':    ('성장 순간', ('growing',), '뒤집고 설 때'),              # 뒤집기 · 기기 · 서기 · 걷기
    'eat':     ('먹는 모습', ('eating',), '이유식 시간'),
    'family':  ('가족과 함께', ('with_family',), '얼굴이 여럿'),
    'held':    ('안긴 모습', ('held',), '품에 쏙'),
    'outing':  ('바깥 나들이', ('outdoor',), '공원 · 바다'),             # 계절 (눈 · 벚꽃 · 단풍 · 물놀이) 포함
    'special': ('특별한 날', ('special_day',), '생일 · 한복'),
    'place':   ('장소가 담긴', ('wide_shot',), '넓게 찍힌'),
    'body':    ('전신이 보이는', ('full_body',), '머리부터 발끝'),
    'play':    ('노는 순간', ('playing',), '장난감 · 책'),
}
MOMENT_ROWS = (('표정과 모습', ('smile', 'eye', 'feeling', 'sleep', 'grow', 'eat')),        # 화면에서 두 줄로
               ('함께와 장소', ('family', 'held', 'outing', 'special', 'place', 'body', 'play')))
DEFAULT_MOMENTS = ('smile', 'eye')
MAX_MOMENTS = 3
RANK_SHARE = (0.5, 0.3, 0.2)    # 누른 순서대로 더 중요하게 (1번 50% · 2번 30% · 3번 20% → 고른 수에 맞춰 다시 나눔 · ✏ 직접 실험)


def clean(values):
    """화면에서 온 값 → 순서 그대로, 아는 이름만, 겹침 없이, 최대 3개 (틀린 값은 버림)"""
    out = []
    for v in values:
        v = (v or '').strip()
        if v in MOMENTS and v not in out:
            out.append(v)
    return out[:MAX_MOMENTS]
