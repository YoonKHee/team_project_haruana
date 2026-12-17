/* ─────────────────────────────────────────────
   B02 결과지 올리기
   - 고른 파일 검사 (최대 장수 · 크기 · 종류) → 미리보기
   - ③ 밝기 안내: 사진을 작은 캔버스에 그려 평균 밝기를 계산, 어두우면 다시 찍게 안내
     (사진은 브라우저 안에서만 계산 · 어디로도 보내지 않음)
   ───────────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', function () {
  const form = document.getElementById('up-form');
  if (!form) return;
  const inputs = form.querySelectorAll('.up-input');
  const frame = document.getElementById('guide-frame');
  const list = document.getElementById('up-previews');
  const msg = document.getElementById('light-msg');
  const count = document.getElementById('up-count');
  const go = document.getElementById('up-go');
  const maxFiles = Number(form.dataset.maxFiles);
  const maxBytes = Number(form.dataset.maxMb) * 1024 * 1024;
  const DARK = 90;   // 평균 밝기(0~255)가 이보다 낮으면 '어두워요'

  // 사진 평균 밝기 계산 (작게 줄여서 빠르게)
  function brightness(file) {
    return new Promise(function (resolve) {
      const img = new Image();
      const url = URL.createObjectURL(file);
      img.onload = function () {
        const c = document.createElement('canvas');
        c.width = 64; c.height = 64;
        const ctx = c.getContext('2d');
        ctx.drawImage(img, 0, 0, 64, 64);
        const d = ctx.getImageData(0, 0, 64, 64).data;
        let sum = 0;
        for (let i = 0; i < d.length; i += 4) sum += 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
        resolve({ url: url, value: sum / (d.length / 4) });
      };
      img.onerror = function () { resolve({ url: url, value: null }); };
      img.src = url;
    });
  }

  function reset(text) {
    list.innerHTML = '';
    list.hidden = true;
    frame.hidden = false;
    msg.hidden = true;
    count.textContent = text;
    go.disabled = true;
  }

  async function show(files, from) {
    // 다른 칸에서 고른 파일은 비움 (한 번에 한 가지 방법으로)
    inputs.forEach(function (inp) { if (inp !== from) inp.value = ''; });

    if (files.length === 0) return reset('결과지를 골라 주세요');
    if (files.length > maxFiles) { from.value = ''; return reset('한 번에 ' + maxFiles + '장까지 올릴 수 있어요'); }
    for (const f of files) {
      if (f.size > maxBytes) { from.value = ''; return reset(f.name + ' 은(는) ' + form.dataset.maxMb + 'MB 보다 커요'); }
    }

    list.innerHTML = '';
    let dark = 0;
    for (const f of files) {
      const li = document.createElement('li');
      if (f.type === 'application/pdf') {
        li.innerHTML = '<span class="pv-pdf">PDF</span>';
      } else {
        const b = await brightness(f);
        const img = document.createElement('img');
        img.src = b.url;
        img.alt = '고른 결과지';
        li.appendChild(img);
        if (b.value !== null && b.value < DARK) { li.classList.add('is-dark'); dark += 1; }
      }
      const name = document.createElement('small');
      name.textContent = f.name;
      li.appendChild(name);
      list.appendChild(li);
    }
    frame.hidden = true;
    list.hidden = false;

    // ③ 밝기 안내
    msg.hidden = false;
    if (dark > 0) {
      msg.className = 'light-msg is-dark';
      msg.textContent = '☼ 조금 어두워요. 밝은 곳으로 옮기면 더 잘 읽혀요.';
    } else {
      msg.className = 'light-msg is-ok';
      msg.textContent = '✓ 잘 보여요. 읽기 시작을 눌러 주세요.';
    }
    count.textContent = files.length + '장 골랐어요';
    go.disabled = false;
  }

  inputs.forEach(function (inp) {
    inp.addEventListener('change', function () { show(Array.from(inp.files), inp); });
  });
});
