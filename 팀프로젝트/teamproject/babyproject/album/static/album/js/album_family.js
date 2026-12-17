/* ─────────────────────────────────────────────
   A05 가족 관리
   - 권한 스위치 · 친가/외가 칩: 누르면 바로 저장 + 확인 문구
   - 코드 복사 버튼: 클립보드에 복사
   - 지금은 서버 저장(POST 처리)이 없어서 문구만 바뀜
     (모델 연결 후: fetch 로 POST → 실패하면 원래대로 되돌림)
   ───────────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', function () {
  const note = document.getElementById('family-note');

  // 권한 스위치
  document.querySelectorAll('.switch input').forEach(function (box) {
    box.addEventListener('change', function () {
      const who = box.closest('tr').dataset.relation;
      // TODO 모델 연결 후 실제 저장: fetch(..., { method: 'POST', body: ... })
      note.textContent = '✓ ' + who + ' · ' + box.dataset.perm + (box.checked ? ' 켰어요' : ' 껐어요');
    });
  });

  // 친가 · 외가 · 그 외
  document.querySelectorAll('.side-chip input').forEach(function (radio) {
    radio.addEventListener('change', function () {
      const who = radio.closest('tr').dataset.relation;
      const name = radio.closest('label').textContent.trim();
      note.textContent = '✓ ' + who + '님을 ' + name + '로 바꿨어요';
    });
  });

  // 코드 · 링크 복사
  document.querySelectorAll('[data-copy]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      if (navigator.clipboard) navigator.clipboard.writeText(btn.dataset.copy);
      btn.textContent = '복사했어요';
    });
  });
});
