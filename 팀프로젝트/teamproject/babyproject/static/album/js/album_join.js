/* ─────────────────────────────────────────────
   A07 가족 참여: 관계 고르기
   - 관계를 고르면 친가 · 외가 · 그 외를 바로 안내 (RELATION_SIDE 표 기준)
   - '직접 입력'을 고르면 입력칸을 보여줌 (직접 입력은 '그 외', 부모가 A05 에서 고칠 수 있음)
   - 가입 · 로그인하고 돌아오면 맡겨 둔 관계를 다시 보여줌
   ───────────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', function () {
  const dataTag = document.getElementById('relation-side');
  const msg = document.getElementById('side-msg');
  const textBox = document.getElementById('relation-text');
  if (!dataTag || !msg) return;

  const sides = JSON.parse(dataTag.textContent);   // { '외할머니': 'maternal', ... }
  const names = { paternal: '친가', maternal: '외가' };

  // 고른 관계에 맞게 안내 문구 · 입력칸 바꾸기
  function show(radio, focus) {
    const direct = radio.value === 'direct';
    textBox.hidden = !direct;
    if (direct) {
      if (focus) textBox.focus();
      msg.textContent = '직접 입력한 관계는 "그 외"로 들어가요. 부모가 나중에 바꿀 수 있어요.';
      return;
    }
    const side = names[sides[radio.value]];
    msg.textContent = side ? '✓ ' + side + ' 가족으로 함께해요' : '✓ "그 외" 가족으로 함께해요';
  }

  document.querySelectorAll('input[name="relation"]').forEach(function (radio) {
    radio.addEventListener('change', function () { show(radio, true); });
  });

  // 가입 · 로그인하고 돌아왔을 때: 맡겨 둔 관계가 이미 골라져 있으면 안내도 바로 보여줌
  const picked = document.querySelector('input[name="relation"]:checked');
  if (picked) show(picked, false);
});
