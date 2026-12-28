"""결과지 항목사전 v3 — 파서(ocr2 · hybrid2)가 코드 · 영문 이름으로 항목을 찾을 때 씀
- RAW: 실제 결과지 항목 구성을 참고한 목록 (그룹|영문 이름|코드|한글 이름) · 값은 없음
- AID: 앱 재료 번호(allergen_seed.csv id) → 그 재료에 해당하는 코드들 (예: 1 달걀 → f1 · f233 · f232 · f75)
- ITEMS: RAW 한 줄 → dict 하나 (아래 for 문에서 만듦)
  {group, name_en, italic(학명이라 기울임), code, name_ko, allergen_id, is_component(성분 항목), food(식품 그룹)}
"""
# (group, name_en, code, name_ko) — 실제 결과지 항목 구성 참고 (값은 없음)
RAW = """IgE|Total IgE||총 IgE
집먼지 진드기|House dust|h1|집먼지
집먼지 진드기|*D. pteronyssinus*|d1|진드기 (Dp)
집먼지 진드기|rDer p 10, (Dp)|d205|집먼지진드기 성분
집먼지 진드기|*D. farinae*|d2|진드기 (Df)
집먼지 진드기|rDer f 2, (Df)|d101|집먼지진드기 성분
집먼지 진드기|*Acarus siro*|d70|저장진드기 (A)
집먼지 진드기|*Tyrophagus putrescentiae*|d72|저장진드기 (T)
곰팡이류|*Penicillium notatum*|m1|페니실리움
곰팡이류|*Cladosporium herbarum*|m2|클라도스포리움
곰팡이류|*Aspergillus fumigatus*|m3|아스퍼질러스
곰팡이류|rAsp f 3, (Aspergillus)|m220|아스퍼질러스 성분
곰팡이류|*Candida albicans*|m5|칸디다
곰팡이류|*Alternaria alternata*|m6|알터나리아
곰팡이류|rAlt a 1, (Alternaria)|m229|알터나리아 성분
곰팡이류|*Rhizopus nigricans*|m11|리조푸스
동물|Cat epithelium & dander|ex102|고양이
동물|rFel d 1, (Cat epithelium)|e94|고양이 성분
동물|Dog dander|e5|개
동물|rCan f 1, (Dog dander)|e101|개 성분
동물|Horse epithelium|e3|말
동물|Guinea pig|e6|기니피그
동물|Mouse/Rat|ex713|생쥐/쥐
동물|Wool, Sheep|e81|양모
동물|Rabbit|e82|토끼
동물|Hamster|e84|햄스터
벌독, 곤충|Bee venom|i1|꿀벌독
벌독, 곤충|rApi m 1, (Bee venom)|i208|꿀벌독 성분
벌독, 곤충|Wasp venom|i3|말벌독
벌독, 곤충|Cockroach|i6|바퀴벌레
나무|Alder|t2|오리나무
나무|rAln g 1, (Alder)|t100|오리나무 성분
나무|Birch|t3|자작나무
나무|rBet v 1, (Birch)|t215|자작나무 성분
나무|rBet v 2, (Birch)|t216|자작나무 성분
나무|Hazel|t4|개암나무
나무|Oak|t7|참나무
나무|rQue a 1, (Oak)|t400|참나무 성분
나무|Elm|t8|느릅나무
나무|Olive|t9|올리브
나무|rOle e 1, (Olive)|t224|올리브 성분
나무|Sycamore Pollen|t11|플라타너스
나무|rPla a 1, (Sycamore)|t241|플라타너스 성분
나무|Willow|t12|버드나무
나무|Cottonwood|t14|미루나무
나무|White ash|t15|물푸레나무
나무|White pine|t16|백송
나무|Japanese cedar|t17|삼나무
나무|Acacia|t19|아카시아
목초|Bermuda grass|g2|우산잔디
목초|Ryegrass|g5|호밀풀
목초|Timothy grass|g6|큰조아재비
목초|rPhl p 1, (Timothy)|g205|큰조아재비 성분
목초|rPhl p 5, (Timothy)|g215|큰조아재비 성분
목초|rPhl p 12, (Timothy)|g212|큰조아재비 성분
목초|Cultivated rye|g12|호밀꽃가루
목초|Sweet vernal grass|g1|향기풀
목초|Orchard grass|g3|오리새
목초|Common reed|g7|갈대
목초|Bent grass|g9|외겨이삭
잡초|Common ragweed|w1|돼지풀
잡초|Mugwort|w6|쑥 꽃가루
잡초|Ox-eye daisy|w7|불란서국화
잡초|Dandelion|w8|민들레
잡초|Plantain|w9|창질경이
잡초|rPla l 1, (Plantain)|w234|창질경이 성분
잡초|Goosefoot, Lamb's quarters|w10|명아주
잡초|Russian thistle|w11|명아주과풀
잡초|Goldenrod|w12|미역취국화
잡초|Cocklebur|w13|도꼬마리
잡초|Common pigweed|w14|털비름
잡초|Japanese hop|w22|환삼덩굴
약물, 화학|Penicilloyl G|c1|페니실린 G
약물, 화학|Penicilloyl V|c2|페니실린 V
약물, 화학|Ampicilloyl|c5|앰피실린
약물, 화학|Amoxicilloyl|c6|아목시실린
약물, 화학|Cefaclor|c7|세파클러
약물, 화학|Clavulanate|c100|클라불란산
약물, 화학|Formaldehyde/Formalin|k80|포름알데히드
약물, 화학|Isocyanate TDI|k75|이소시아네이트 TDI
약물, 화학|Isocyanate MDI|k76|이소시아네이트 MDI
약물, 화학|Isocyanate HDI|k77|이소시아네이트 HDI
기타|Hevea latex|k82|라텍스
기타|rHev b 1, (Latex)|k215|라텍스 성분
기타|Silkworm, pupa|f743|번데기
기타|CCD|o214|CCD 항원
육류|Pork|f26|돼지고기
육류|nSus s 1, (Pork)|e222|돼지고기 성분
육류|Beef|f27|소고기
육류|nAlpha-Gal, (Beef)|o215|소고기 성분
육류|Lamb meat|f88|양고기
육류|Chicken|f83|닭고기
유제품|Milk|f2|우유
유제품|nBos d 4, (Milk)|f76|우유 성분
유제품|nBos d 5, (Milk)|f77|우유 성분
유제품|nBos d 8, (Milk)|f78|우유 성분
유제품|Cheese, cheddar type|f81|치즈
알|Egg white|f1|계란흰자
알|nGal d 1, (Egg)|f233|계란 성분
알|nGal d 2, (Egg)|f232|계란 성분
알|Egg yolk|f75|계란노른자
어패류|Codfish|f3|대구
어패류|rGad c 1, (Cod)|f426|대구 성분
어패류|Mackerel|f206|고등어
어패류|Tuna|f40|참치
어패류|Salmon|f41|연어
어패류|Eel|f264|장어
어패류|Plaice|f254|가자미
어패류|Anchovy|f313|멸치
어패류|Pacific squid|f58|오징어
어패류|Crab|f23|게
어패류|Shrimp|f24|새우
어패류|rPen a 1, (Shrimp)|f351|새우 성분
어패류|Lobster|f80|랍스터
어패류|Blue mussel|f37|홍합
어패류|Oyster|f290|굴
어패류|Clam|f207|조개
어패류|Scallop|f338|가리비
곡류, 견과류|Wheat|f4|밀가루
곡류, 견과류|rTri a 19, (Wheat)|f416|밀가루 성분
곡류, 견과류|nGliadin, (Wheat)|f98|밀가루 성분
곡류, 견과류|nGluten, (Wheat)|f79|밀가루 성분
곡류, 견과류|Rye|f5|호밀
곡류, 견과류|Barley|f6|보리
곡류, 견과류|Corn|f8|옥수수
곡류, 견과류|Rice|f9|쌀
곡류, 견과류|Sesame|f10|참깨
곡류, 견과류|Buckwheat|f11|메밀
곡류, 견과류|rFag e 2, (Buckwheat)|f582|메밀 성분
곡류, 견과류|rFag e 3, (Buckwheat)|f583|메밀 성분
곡류, 견과류|Hazel nut|f17|헤이즐넛
곡류, 견과류|rCor a 1, (Hazelnut)|f428|헤이즐넛 성분
곡류, 견과류|rCor a 8, (Hazelnut)|f425|헤이즐넛 성분
곡류, 견과류|Brazil nut|f18|브라질넛
곡류, 견과류|Coconut|f36|코코넛
곡류, 견과류|Cashew nut|f202|캐슈넛
곡류, 견과류|Walnut|f256|호두
곡류, 견과류|rJug r 1, (Walnut)|f441|호두 성분
곡류, 견과류|rJug r 3, (Walnut)|f442|호두 성분
곡류, 견과류|Sweet chestnut|f299|밤
곡류, 견과류|Almond|f20|아몬드
곡류, 견과류|Macadamia nut|f345|마카다미아
씨앗류|Peanut|f13|땅콩
씨앗류|rAra h 1, (Peanut)|f422|땅콩 성분
씨앗류|rAra h 2, (Peanut)|f423|땅콩 성분
씨앗류|rAra h 3, (Peanut)|f424|땅콩 성분
씨앗류|rAra h 8, (Peanut)|f352|땅콩 성분
씨앗류|rAra h 9, (Peanut)|f427|땅콩 성분
씨앗류|Soy bean|f14|콩
씨앗류|rGly m 4, (Soybean)|f353|콩 성분
씨앗류|nGly m 5, (Soybean)|f431|콩 성분
씨앗류|nGly m 6, (Soybean)|f432|콩 성분
씨앗류|White bean|f15|흰강낭콩
씨앗류|Cacao|f93|카카오
씨앗류|Pine nut|f253|잣
씨앗류|Sunflower seed|k84|해바라기씨
과일, 야채|Tomato|f25|토마토
과일, 야채|Carrot|f31|당근
과일, 야채|Orange|f33|오렌지
과일, 야채|Potato|f35|감자
과일, 야채|Strawberry|f44|딸기
과일, 야채|Apple|f49|사과
과일, 야채|rMal d 1, (Apple)|f434|사과 성분
과일, 야채|rMal d 3, (Apple)|f435|사과 성분
과일, 야채|Celery|f85|샐러리
과일, 야채|Peach|f95|복숭아
과일, 야채|rPru p 1, (Peach)|f419|복숭아 성분
과일, 야채|rPru p 4, (Peach)|f421|복숭아 성분
과일, 야채|Cucumber|f244|오이
과일, 야채|Garlic|f47|마늘
과일, 야채|Onion|f48|양파
과일, 야채|Kiwi|f84|키위
과일, 야채|Mango|f91|망고
과일, 야채|Banana|f92|바나나
효모, 버섯|Yeast, baker's|f45|효모
효모, 버섯|Mushroom|f212|버섯"""
# allergen_seed.csv id 연결 (부모 재료)
AID = {1:"f1 f233 f232 f75",2:"f2 f76 f77 f78 f81",3:"f11 f582 f583",4:"f13 f422 f423 f424 f352 f427",
5:"f14 f353 f431 f432",6:"f4 f416 f98 f79",7:"f206",8:"f23",9:"f24 f351",10:"f26 e222",11:"f95 f419 f421",
12:"f25",14:"f256 f441 f442",15:"f83",16:"f27 o215",17:"f58",18:"f207 f338",19:"f290",21:"f37",22:"f253",
23:"f10",25:"f20",26:"f202"}
# 거꾸로: 코드 → 재료 번호 (예: 'f75' → 1)
CODE2AID = {c:a for a,s in AID.items() for c in s.split()}
# 식품 그룹 (나머지는 흡입 · 곰팡이 · 동물 등)
FOOD_GROUPS = {"육류","유제품","알","어패류","곡류, 견과류","씨앗류","과일, 야채","효모, 버섯"}
# RAW 를 한 줄씩 나눠 dict 로
ITEMS=[]
for line in RAW.splitlines():
    g,en,code,ko=line.split("|")
    # 성분 항목: 'rDer p 10, (Dp)' 처럼 r · n 으로 시작 + 대문자 + 쉼표 (재조합 · 천연 단백질 성분)
    comp = en.startswith(("r","n")) and "," in en and en[1].isupper()
    ITEMS.append(dict(group=g,name_en=en.strip("*"),italic=en.startswith("*"),code=code,name_ko=ko,
        allergen_id=CODE2AID.get(code,""),is_component=int(comp),food=int(g in FOOD_GROUPS)))
