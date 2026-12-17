/* ─────────────────────────────────────────────
   A03 앨범 달력: 주 단위로 이어지는 달력
   1) 처음 열면 ?ym 의 달(없으면 이번 달) 첫 주로 이동
   2) 위아래로 넘기면(휠 · 터치 · 마우스 드래그) 한 주씩 움직임
   3) 지금 보이는 달을 찾아서 위쪽 달 · 생후 기간 · 요약 · 첫 순간을 바꿔 끼움
   4) ‹ › 를 누르면 이전 · 다음 달 첫 주로 이동
   ───────────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', function () {
  const scroller = document.getElementById('week-scroll');
  const dataTag = document.getElementById('cal-months');
  if (!scroller || !dataTag) return;

  const months = JSON.parse(dataTag.textContent);   // 서버가 넘긴 달마다 요약
  const weeks = Array.from(scroller.querySelectorAll('.week'));
  const days = Array.from(scroller.querySelectorAll('.day'));
  const prevBtn = document.querySelector('[data-go="prev"]');
  const nextBtn = document.querySelector('[data-go="next"]');
  let currentYm = null;

  // 그 달 1일이 있는 주 (화면 위로 맞출 줄)
  function firstWeekOf(ym) {
    const day = scroller.querySelector('.day[data-ym="' + ym + '"]');
    return day ? day.closest('.week') : null;
  }

  function scrollToMonth(ym, smooth) {
    const week = firstWeekOf(ym);
    if (week) scroller.scrollTo({ top: week.offsetTop, behavior: smooth ? 'smooth' : 'auto' });
  }

  // 지금 보이는 달: 보이는 범위 가운데쯤 있는 주의 달 (주의 달 = 목요일 칸 기준)
  function visibleYm() {
    const middle = scroller.scrollTop + scroller.clientHeight / 3;
    let ym = weeks[0].dataset.ym;
    for (const week of weeks) {
      if (week.offsetTop > middle) break;
      ym = week.dataset.ym;
    }
    return ym;
  }

  // 위쪽 달 · 요약 바꿔 끼우기
  function render(ym) {
    if (ym === currentYm || !months[ym]) return;
    currentYm = ym;
    const m = months[ym];

    document.getElementById('cal-month').textContent = m.month;
    document.getElementById('cal-year').textContent = m.year + '년 ' + m.month + '월';
    document.getElementById('cal-age').textContent = m.is_future
      ? '아직 오지 않은 달이에요'
      : '생후 ' + m.age + '개월 · ' + m.days + '일';
    document.getElementById('cal-photos').textContent = m.photos + '장';
    document.getElementById('cal-days').textContent = m.photo_days + '일';
    document.getElementById('cal-firsts').textContent = m.firsts.length + '개';
    document.getElementById('cal-first-label').textContent = m.month + '월 첫 순간';

    // 첫 순간 목록 (글자는 textContent 로만 넣음)
    const list = document.getElementById('cal-first-list');
    list.replaceChildren();
    if (m.firsts.length === 0) {
      const empty = document.createElement('span');
      empty.className = 'empty-text';
      empty.textContent = '아직 없어요';
      list.append(empty);
    }
    m.firsts.forEach(function (f) {
      const item = document.createElement('span');
      item.className = 'first-item';
      const stamp = document.createElement('span');
      stamp.className = 'first-stamp';
      stamp.textContent = '첫';
      const date = document.createElement('small');
      date.textContent = f.date;
      item.append(stamp, f.name + ' ', date);
      list.append(item);
    });

    // 화살표: 갈 달이 없으면 흐리게
    prevBtn.classList.toggle('is-off', !m.prev);
    nextBtn.classList.toggle('is-off', !m.next);

    // 다른 달 칸은 연하게
    days.forEach(function (d) { d.classList.toggle('is-other', d.dataset.ym !== ym); });
  }

  // ‹ › : 이전 · 다음 달 첫 주로
  [prevBtn, nextBtn].forEach(function (btn) {
    btn.addEventListener('click', function (e) {
      e.preventDefault();
      const target = months[currentYm][btn.dataset.go];
      if (target) scrollToMonth(target, true);
    });
  });

  // 스크롤할 때마다 보이는 달 확인 (한 화면에 한 번만 계산)
  let ticking = false;
  scroller.addEventListener('scroll', function () {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(function () { render(visibleYm()); ticking = false; });
  });

  // 마우스로 잡고 위아래로 드래그 (터치 · 휠은 브라우저가 알아서 스크롤)
  let dragStartY = 0, dragStartTop = 0, dragging = false, moved = false;
  scroller.addEventListener('pointerdown', function (e) {
    if (e.pointerType !== 'mouse') return;
    dragging = true;
    moved = false;
    dragStartY = e.clientY;
    dragStartTop = scroller.scrollTop;
  });
  window.addEventListener('pointermove', function (e) {
    if (!dragging) return;
    const dy = e.clientY - dragStartY;
    if (Math.abs(dy) > 5 && !moved) {
      moved = true;
      scroller.classList.add('is-dragging');   // 드래그 중에는 주 맞춤 끄기
    }
    if (moved) scroller.scrollTop = dragStartTop - dy;
  });
  window.addEventListener('pointerup', function () {
    if (!dragging) return;
    dragging = false;
    scroller.classList.remove('is-dragging');  // 놓으면 가까운 주로 딱 맞춤
  });
  // 드래그한 뒤에는 날짜 칸 클릭으로 치지 않기
  scroller.addEventListener('click', function (e) {
    if (moved) { e.preventDefault(); moved = false; }
  }, true);
  scroller.addEventListener('dragstart', function (e) { e.preventDefault(); });   // 링크 끌기 막기

  // 처음 열 때
  scrollToMonth(scroller.dataset.start, false);
  render(visibleYm());
});
