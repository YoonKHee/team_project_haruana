/* ─────────────────────────────────────────────
   A04 사진 상세: 공개 범위 칩을 누르면 바로 저장
   - 저장 버튼 없이, 누르는 순간 서버에 보내고 아래에 확인 문구를 띄움
   - 지금은 서버 저장(POST 처리)이 없어서 문구만 바뀜
     (모델 연결 후: fetch 로 같은 주소에 POST → 실패하면 원래 칩으로 되돌림)
   ───────────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', function () {
  const form = document.getElementById('visibility-form');
  const note = document.getElementById('visibility-note');
  if (!form || !note) return;

  form.addEventListener('change', function (e) {
    if (e.target.name !== 'visibility') return;
    const name = e.target.closest('label').textContent.trim();   // 고른 칩 이름 (예: 친가만)

    // TODO 모델 연결 후 실제 저장
    // fetch(location.href, { method: 'POST', body: new FormData(form) })

    // 문구 만들기: 나만 보기 → '나만 보기로', 친가만 → '친가에게만 보이게', 가족 모두 → '가족 모두에게 보이게'
    let text;
    if (name === '나만 보기') text = '나만 보기로';
    else if (name.endsWith('만')) text = name.slice(0, -1) + '에게만 보이게';
    else text = name + '에게 보이게';
    note.textContent = '✓ ' + text + ' 바꿨어요';
  });
});
