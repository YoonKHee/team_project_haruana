from .models import FamilyGroup


# 기존 그룹은 유지하고 최초 생성할 때만 등록 회원과 기본 이름을 지정합니다.
def ensure_family_group(child):
    suffix = ' 가족'
    limit = FamilyGroup._meta.get_field('name').max_length - len(suffix)
    name = child.name[:limit].rstrip() + suffix
    return FamilyGroup.objects.get_or_create(
        child=child, defaults={'owner_id': child.member_id, 'name': name}
    )
