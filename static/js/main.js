(() => {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const touch = matchMedia('(hover: none)').matches;
  const $ = s => document.querySelector(s);

  // loader
  const hide = () => $('#loader')?.classList.add('done');
  addEventListener('load', () => setTimeout(hide, reduce ? 0 : 500)); setTimeout(hide, 2500);

  // theme + mobile menu
  $('#theme')?.addEventListener('click', () => {
    const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = t; try { localStorage.setItem('sb-theme', t); } catch (e) {}
  });
  const burger = $('.burger');
  burger?.addEventListener('click', () => burger.setAttribute('aria-expanded', $('#menu').classList.toggle('open')));

  // reveal on scroll + animated counters
  const count = el => {
    const end = +el.dataset.count; if (reduce || !end) { el.textContent = end; return; }
    const t0 = performance.now();
    const step = t => { const p = Math.min((t - t0) / 1200, 1); el.textContent = Math.round(end * p); if (p < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  };
  const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }), { threshold: .12 });
  document.querySelectorAll('.reveal').forEach(el => io.observe(el));
  const co = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { count(e.target); co.unobserve(e.target); } }));
  document.querySelectorAll('[data-count]').forEach(el => co.observe(el));

  // cursor glow + card highlight (desktop only)
  if (!touch && !reduce) {
    const g = $('#cursor-glow'); g.style.opacity = 1;
    addEventListener('pointermove', e => { g.style.transform = `translate(${e.clientX}px,${e.clientY}px)`; });
    document.addEventListener('pointermove', e => {
      const c = e.target.closest?.('.tilt'); if (!c) return; const r = c.getBoundingClientRect();
      c.style.boxShadow = `0 0 28px #8B5CF655, inset ${(e.clientX - r.left - r.width / 2) / 20}px ${(e.clientY - r.top - r.height / 2) / 20}px 30px #22D3EE11`;
    });
    document.addEventListener('pointerout', e => { const c = e.target.closest?.('.tilt'); if (c) c.style.boxShadow = ''; });
  }

  // lightweight particles, paused when tab hidden
  const cv = $('#particles'); if (!cv || reduce) return;
  const ctx = cv.getContext('2d'); let w, h, raf, ps = [];
  const size = () => { w = cv.width = innerWidth; h = cv.height = innerHeight; ps = Array.from({ length: touch ? 25 : 60 }, () => ({ x: Math.random() * w, y: Math.random() * h, r: Math.random() * 1.8 + .4, vx: (Math.random() - .5) * .25, vy: (Math.random() - .5) * .25 })); };
  const draw = () => {
    ctx.clearRect(0, 0, w, h); ctx.fillStyle = 'rgba(34,211,238,.6)';
    for (const p of ps) { p.x = (p.x + p.vx + w) % w; p.y = (p.y + p.vy + h) % h; ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, 7); ctx.fill(); }
    raf = requestAnimationFrame(draw);
  };
  size(); addEventListener('resize', size); draw();
  document.addEventListener('visibilitychange', () => { cancelAnimationFrame(raf); if (!document.hidden) draw(); });
})();
