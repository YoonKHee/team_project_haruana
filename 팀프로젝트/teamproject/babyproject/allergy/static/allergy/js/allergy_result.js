// B03 읽은 결과 확인
// - 수치를 고치면 Class 를 기준표대로 자동으로 바꿈 (서버 views.value_to_class 와 같은 규칙)
// - Class 를 직접 바꾸면 그 줄은 자동 계산을 멈추고 "직접 바꿈" 표시
// - '다시 봐 주세요' 줄을 고치면 표시를 지움
document.addEventListener('DOMContentLoaded', () => {
  const ranges = JSON.parse(document.getElementById('class-ranges').textContent);
  const countEl = document.getElementById('unsure-count');
  const note = document.getElementById('unsure-note');
  const excluded = JSON.parse(document.getElementById('excluded-names').textContent);
  const POSITIVE_FROM = 2;

  // 이번 결과 한눈에: 표의 지금 값으로 다시 계산
  function updateGlance() {
    const pos = [];
    document.querySelectorAll('.rs-row').forEach((row) => {
      const name = row.querySelector('.rs-name').value.trim();
      const klass = parseInt(row.querySelector('.rs-class').value, 10);
      if (name && klass >= POSITIVE_FROM) pos.push(name);
    });
    const already = pos.filter((n) => excluded.includes(n));
    const fresh = pos.filter((n) => !excluded.includes(n));
    document.getElementById('g-pos-count').textContent = pos.length;
    document.getElementById('g-pos').textContent = pos.join(' · ');
    document.getElementById('g-already').textContent = already.join(' · ') || '없어요';
    document.getElementById('g-new').textContent = fresh.join(' · ') || '없어요';
  }

  function toClass(v) {
    for (const [c, low, high] of ranges) {
      if ((low === null || v >= low) && (high === null || v < high)) return c;
    }
    return 0;
  }
  function paint(select) {
    select.className = select.className.replace(/\bc\d\b/, 'c' + select.value);
  }
  function clearUnsure(row) {
    if (!row.classList.contains('is-unsure')) return;
    row.classList.remove('is-unsure');
    row.querySelector('.rs-flag')?.remove();
    row.querySelector('.rs-unsure')?.remove();
    const left = document.querySelectorAll('.rs-row.is-unsure').length;
    if (countEl) countEl.textContent = left;
    if (note && left === 0) note.hidden = true;
  }

  document.querySelectorAll('.rs-row').forEach((row) => {
    const value = row.querySelector('.rs-value');
    const select = row.querySelector('.rs-class');
    const manual = row.querySelector('.rs-manual');

    value.addEventListener('input', () => {
      clearUnsure(row);
      row.classList.remove('is-error');
      row.querySelector('.rs-err')?.remove();
      const v = parseFloat(value.value);
      if (!Number.isNaN(v) && v >= 0 && !select.dataset.manual) {
        select.value = toClass(v);
        paint(select);
      }
      updateGlance();
    });
    row.querySelector('.rs-name').addEventListener('input', () => { clearUnsure(row); updateGlance(); });
    select.addEventListener('change', () => {
      clearUnsure(row);
      select.dataset.manual = '1';
      manual.hidden = false;
      paint(select);
      updateGlance();
    });
  });
});
