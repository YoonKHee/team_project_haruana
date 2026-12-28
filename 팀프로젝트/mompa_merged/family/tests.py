from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from django.core.management import call_command
from django.urls import reverse
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone
from child.models import Child, GrowthMeasurement
from member.models import Member
from .models import FamilyGroup, FamilyMember, InviteCode


class FamilyModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Member.objects.create(email='owner@example.com', nickname='보호자', signup_type='mother')
        cls.relative = Member.objects.create(email='relative@example.com', nickname='참여자', signup_type='family')
        cls.child = Child.objects.create(member=cls.owner, name='테스트 아이', birth_date=timezone.localdate(), gender='unknown')
        cls.group = FamilyGroup.objects.create(child=cls.child, owner=cls.owner, name='테스트 가족')

    # 기존 설계의 5/12/6 컬럼과 안전한 초기값을 확인합니다.
    def test_schema_and_pending_defaults(self):
        self.assertEqual([len(model._meta.local_fields) for model in [FamilyGroup, FamilyMember, InviteCode]], [5, 12, 6])
        membership = FamilyMember.objects.create(group=self.group, member=self.relative, relation='이모')
        self.assertEqual(membership.status, 'pending')
        self.assertIsNone(membership.approved_at)
        self.assertIsNone(membership.last_seen_at)
        self.assertFalse(any([membership.perm_album_view, membership.perm_album_upload, membership.perm_record_view, membership.perm_allergy_view]))

    def test_group_owner_must_match_child(self):
        with self.assertRaises(ValidationError):
            FamilyGroup.objects.create(child=self.child, owner=self.relative, name='다른 소유자')

    # 모델 검증과 DB 고유 제약이 모두 아이별 중복 그룹을 차단합니다.
    def test_one_group_per_child(self):
        self.assertEqual(self.child.family_group, self.group)
        duplicate = FamilyGroup(child=self.child, owner=self.owner, name='중복 그룹')
        with self.assertRaises(ValidationError):
            duplicate.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            FamilyGroup.objects.bulk_create([duplicate])

    # 같은 코드를 유지한 채 여러 회원이 참여할 수 있고 비활성화해도 승인 권한은 유지됩니다.
    def test_optional_expiry_and_member_permissions(self):
        invite = InviteCode.objects.create(group=self.group, code_hash='test-only-hash', is_active=True)
        other = Member.objects.create(email='other@example.com', nickname='참여자2', signup_type='family')
        approved = FamilyMember.objects.create(group=self.group, member=self.relative, relation='이모',
                                               status='approved', approved_at=timezone.now(), perm_record_view=True)
        FamilyMember.objects.create(group=self.group, member=other, relation='삼촌')
        self.assertEqual(self.group.memberships.count(), 2)
        invite.refresh_from_db()
        self.assertIsNone(invite.expires_at)
        self.assertTrue(invite.is_active)
        with self.assertRaises(ValidationError):
            InviteCode.objects.create(group=self.group, code_hash='another-test-hash', is_active=True)
        invite.is_active = False
        invite.save()
        approved.refresh_from_db()
        self.assertEqual(approved.status, 'approved')
        self.assertTrue(approved.perm_record_view)
        invite.is_active = True
        invite.save()
        self.assertEqual(self.group.invite_codes.get(is_active=True).pk, invite.pk)

    def test_duplicate_membership(self):
        FamilyMember.objects.create(group=self.group, member=self.relative, relation='이모')
        with self.assertRaises(ValidationError):
            FamilyMember.objects.create(group=self.group, member=self.relative, relation='이모')
        with self.assertRaises(IntegrityError), transaction.atomic():
            FamilyMember.objects.bulk_create([FamilyMember(group=self.group, member=self.relative, relation='이모')])

    def test_pending_permission_rejected(self):
        with self.assertRaises(ValidationError):
            FamilyMember.objects.create(group=self.group, member=self.relative, relation='이모', perm_record_view=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            FamilyMember.objects.bulk_create([FamilyMember(group=self.group, member=self.relative, relation='이모', perm_record_view=True)])

    def test_approval_date_and_permissions(self):
        with self.assertRaises(ValidationError):
            FamilyMember.objects.create(group=self.group, member=self.relative, relation='이모', status='approved')
        membership = FamilyMember.objects.create(group=self.group, member=self.relative, relation='이모', status='approved', approved_at=timezone.now(), perm_album_view=True)
        self.assertTrue(membership.perm_album_view)
        membership.status = 'removed'
        with self.assertRaises(ValidationError):
            membership.save()
        membership.perm_album_view = False
        membership.save()
        self.assertEqual(FamilyMember.objects.get(pk=membership.pk).status, 'removed')

    def test_invite_hash_and_active_uniqueness(self):
        import hashlib
        now = timezone.now()
        first_hash = hashlib.sha256(b'test-only-first').hexdigest()
        second_hash = hashlib.sha256(b'test-only-second').hexdigest()
        first = InviteCode.objects.create(group=self.group, code_hash=first_hash, expires_at=now + timedelta(days=1))
        self.assertFalse(first.is_active)
        first.is_active = True
        first.save()
        with self.assertRaises(ValidationError):
            InviteCode.objects.create(group=self.group, code_hash=first_hash, expires_at=now + timedelta(days=1))
        with self.assertRaises(IntegrityError), transaction.atomic():
            InviteCode.objects.bulk_create([InviteCode(group=self.group, code_hash=second_hash, expires_at=now + timedelta(days=1), is_active=True)])
        first.is_active = False
        first.save()
        second = InviteCode.objects.create(group=self.group, code_hash=second_hash, expires_at=now + timedelta(days=1), is_active=True)
        self.assertEqual(InviteCode.objects.get(group=self.group, is_active=True).pk, second.pk)
        self.assertNotIn(second_hash, str(second))

    def test_protected_relations(self):
        FamilyMember.objects.create(group=self.group, member=self.relative, relation='이모')
        for obj in [self.child, self.owner, self.relative, self.group]:
            with self.assertRaises(ProtectedError):
                obj.delete()


class FamilyRegistrationTests(TestCase):
    def setUp(self):
        self.owner = Member.objects.create(email='parent@example.com', nickname='보호자', signup_type='mother')
        session = self.client.session
        session['session_id'] = str(self.owner.pk)
        session.save()
        self.url = reverse('child:child_register')
        self.data = {'name': '첫째', 'birth_date': timezone.localdate(), 'gender': 'unknown',
                     'measured_date': timezone.localdate(), 'height_cm': '52.0'}

    # 등록 회원과 성장기록을 확인하고, 같은 회원의 다른 아이도 독립된 그룹을 갖는지 검사합니다.
    def test_register_children(self):
        self.assertEqual(self.client.post(self.url, self.data).status_code, 302)
        child = Child.objects.get()
        self.assertEqual(child.family_group.owner, self.owner)
        self.assertEqual(child.family_group.name, '첫째 가족')
        self.assertEqual(GrowthMeasurement.objects.get().child, child)
        data = {'name': '가' * 50, 'birth_date': timezone.localdate(), 'gender': 'unknown'}
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual(Child.objects.get(name=data['name']).family_group.name, '가' * 47 + ' 가족')
        self.assertEqual(FamilyGroup.objects.count(), 2)
        self.assertEqual(GrowthMeasurement.objects.count(), 1)

    # 그룹 저장 실패 시 아이와 성장기록도 남지 않아야 합니다.
    def test_registration_rollback(self):
        with patch.object(FamilyGroup, 'save', side_effect=IntegrityError('테스트용 저장 실패')):
            with self.assertRaises(IntegrityError):
                self.client.post(self.url, self.data)
        self.assertFalse(Child.objects.exists())
        self.assertFalse(GrowthMeasurement.objects.exists())
        self.assertFalse(FamilyGroup.objects.exists())

    # 여러 번 실행해도 기존 그룹의 이름, 소유자, 생성 일시는 유지합니다.
    def test_backfill_only_missing_groups(self):
        first, second = [Child.objects.create(member=self.owner, name=name, birth_date=timezone.localdate(),
                                               gender='unknown') for name in ['첫째', '둘째']]
        group = FamilyGroup.objects.create(child=first, owner=self.owner, name='기존 그룹')
        original = FamilyGroup.objects.values().get(pk=group.pk)
        for _ in range(2):
            call_command('backfill_family_groups', stdout=StringIO())
            self.assertEqual(FamilyGroup.objects.count(), 2)
            self.assertEqual(FamilyGroup.objects.values().get(pk=group.pk), original)
            self.assertEqual(second.family_group.name, '둘째 가족')
            self.assertEqual(second.family_group.owner, self.owner)
