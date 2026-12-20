(() => {
  document.querySelectorAll('input[data-toggle]').forEach(inp => {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'btn ghost sm'; b.textContent = 'Show'; b.setAttribute('aria-label', 'Show or hide password');
    b.onclick = () => { const show = inp.type === 'password'; inp.type = show ? 'text' : 'password'; b.textContent = show ? 'Hide' : 'Show'; };
    inp.after(b);
    if (inp.hasAttribute('data-strength')) {
      const m = document.createElement('small'); m.className = 'muted'; m.setAttribute('aria-live', 'polite'); b.after(m);
      inp.addEventListener('input', () => {
        const v = inp.value; let s = 0;
        if (v.length >= 8) s++; if (v.length >= 12) s++; if (/[a-z]/.test(v) && /[A-Z]/.test(v)) s++; if (/\d/.test(v)) s++; if (/[^A-Za-z0-9]/.test(v)) s++;
        m.textContent = v ? ['Very weak', 'Weak', 'Fair', 'Good', 'Strong', 'Very strong'][s] : '';
      });
    }
  });
})();
