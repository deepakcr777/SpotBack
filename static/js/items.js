(() => {
  const input = document.getElementById('images'), box = document.getElementById('preview'); if (!input) return;
  let files = [];
  const sync = () => {
    const dt = new DataTransfer(); files.forEach(f => dt.items.add(f)); input.files = dt.files; box.innerHTML = '';
    files.forEach((f, i) => {
      const d = document.createElement('div'); d.className = 'pv';
      const img = document.createElement('img'); img.src = URL.createObjectURL(f); img.alt = '';
      const b = document.createElement('button'); b.type = 'button'; b.textContent = '×'; b.setAttribute('aria-label', 'Remove image');
      b.onclick = () => { files.splice(i, 1); sync(); };
      d.append(img, b); box.append(d);
    });
  };
  input.addEventListener('change', () => { files = files.concat([...input.files]).slice(0, 5); sync(); });
})();
