/* ─────────────────────────────────────────────
   A03-1 여러 장 고르기
   - 체크한 장수를 막대에 보여주고, 0장이면 버튼을 막아 둠
   ───────────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', function () {
  const form = document.getElementById('bulk-form');
  if (!form) return;   // 고르기 모드가 아닐 때

  const picks = form.querySelectorAll('.pick');
  const count = document.getElementById('bulk-count');
  const buttons = form.querySelectorAll('.bulk-btn');

  function update() {
    const n = form.querySelectorAll('.pick:checked').length;
    count.textContent = n ? n + '장 골랐어요' : '사진을 눌러서 골라 주세요';
    buttons.forEach(function (b) {
      if (b.tagName === 'BUTTON') b.disabled = n === 0;
      else b.setAttribute('aria-disabled', n === 0 ? 'true' : 'false');
    });
  }
  picks.forEach(function (p) { p.addEventListener('change', update); });

  // 0장일 때 휴지통 링크(확인 창 열기) 막기
  form.querySelector('a.bulk-btn').addEventListener('click', function (e) {
    if (this.getAttribute('aria-disabled') === 'true') e.preventDefault();
  });
  update();
});
