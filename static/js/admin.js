(() => {
  const el = document.getElementById('chart-data'); if (!el) return;
  addEventListener('load', () => {
    if (!window.Chart) return;
    const d = JSON.parse(el.textContent), muted = '#94A3B8', colors = ['#8B5CF6', '#22D3EE', '#6366F1', '#F59E0B', '#F43F5E', '#22C55E', '#EAB308'];
    const opts = { plugins: { legend: { display: false } }, scales: { x: { ticks: { color: muted } }, y: { beginAtZero: true, ticks: { precision: 0, color: muted } } } };
    const mk = (id, type, key, color) => { const c = document.getElementById(id); if (c) new Chart(c, { type, data: { labels: d[key].labels, datasets: [{ data: d[key].values, borderColor: color, backgroundColor: color + '99', tension: .3, borderRadius: 6 }] }, options: opts }); };
    mk('c-users', 'line', 'users', colors[0]); mk('c-missing', 'bar', 'missing', colors[1]); mk('c-found', 'bar', 'found', colors[2]);
    mk('c-sightings', 'line', 'sightings', colors[3]); mk('c-returns', 'bar', 'returns', colors[5]); mk('c-moderation', 'bar', 'moderation', colors[4]);
    const cl = document.getElementById('c-claims');
    if (cl && Object.keys(d.claims).length) new Chart(cl, { type: 'doughnut', data: { labels: Object.keys(d.claims), datasets: [{ data: Object.values(d.claims), backgroundColor: colors, borderWidth: 0 }] }, options: { plugins: { legend: { labels: { color: muted } } } } });
  });
})();
