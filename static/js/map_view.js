(() => {
  const el = document.getElementById('bigmap'); if (!el) return;
  if (!window.L) { el.outerHTML = '<p class="muted">Map unavailable right now. <a href="/search">Use search</a> instead.</p>'; return; }
  const map = L.map(el).setView([20.59, 78.96], 4);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap contributors', maxZoom: 19 }).addTo(map);
  const layer = L.layerGroup().addTo(map), form = document.getElementById('map-filters');
  const color = { missing: '#8B5CF6', found: '#22D3EE', sighting: '#F59E0B' };
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let first = true;
  async function load() {
    const p = new URLSearchParams(); const kinds = [...form.querySelectorAll('[name=kind]:checked')].map(x => x.value);
    if (!kinds.length) { layer.clearLayers(); document.getElementById('map-count').textContent = 'Select at least one type.'; return; }
    p.set('type', kinds.length === form.querySelectorAll('[name=kind]').length ? 'all' : kinds[0]);
    if (p.get('type') !== 'all' && kinds.length > 1) p.set('type', 'all');
    ['category', 'q', 'area'].forEach(k => form.elements[k].value && p.set(k, form.elements[k].value));
    let data = []; try { data = await (await fetch('/api/map?' + p)).json(); } catch (e) { return; }
    data = data.filter(d => kinds.includes(d.kind === 'sighting' ? 'sightings' : d.kind));
    layer.clearLayers();
    data.forEach(d => L.circleMarker([d.lat, d.lng], { radius: 9, color: color[d.kind], fillOpacity: .6 }).addTo(layer)
      .bindTooltip(`<b>${esc(d.title)}</b><br>${esc(d.kind)} · ${esc(d.category)}<br>${esc(d.when)}`)
      .bindPopup(`<a href="${esc(d.url)}">${esc(d.title)}</a>`));
    document.getElementById('map-count').textContent = data.length + ' item(s) with a map location';
    if (first && data.length) { map.fitBounds(L.latLngBounds(data.map(d => [d.lat, d.lng])).pad(.3)); first = false; }
  }
  let t; form.addEventListener('input', () => { clearTimeout(t); t = setTimeout(load, 300); }); load();
})();
