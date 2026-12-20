(() => {
  const dash = document.getElementById('dash');
  try { if (localStorage.getItem('sb-side') === '1') dash.classList.add('collapsed'); } catch (e) {}
  document.getElementById('side-toggle')?.addEventListener('click', () => {
    const c = dash.classList.toggle('collapsed');
    try { localStorage.setItem('sb-side', c ? '1' : '0'); } catch (e) {}
  });
  const data = document.getElementById('chart-data');
  if (!data) return;
  addEventListener('load', () => {
    if (!window.Chart) return;   // graceful fallback if CDN blocked
    const d = JSON.parse(data.textContent), muted = '#94A3B8';
    const palette = ['#8B5CF6', '#22D3EE', '#6366F1', '#F59E0B', '#F43F5E', '#22C55E'];
    const s = document.getElementById('c-status'), m = document.getElementById('c-month');
    if (s) new Chart(s, { type: 'doughnut', data: { labels: Object.keys(d.status), datasets: [{ data: Object.values(d.status), backgroundColor: palette, borderWidth: 0 }] }, options: { plugins: { legend: { labels: { color: muted } } } } });
    if (m) new Chart(m, { type: 'bar', data: { labels: Object.keys(d.monthly), datasets: [{ data: Object.values(d.monthly), backgroundColor: '#8B5CF6', borderRadius: 6 }] }, options: { plugins: { legend: { display: false } }, scales: { x: { ticks: { color: muted } }, y: { beginAtZero: true, ticks: { precision: 0, color: muted } } } } });
  });
})();
