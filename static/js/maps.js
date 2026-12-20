(() => {
  const el = document.getElementById('map'); if (!el) return;
  if (!window.L) { el.outerHTML = '<p class="muted">Map unavailable. The text location still works.</p>'; return; }
  const lat = parseFloat(el.dataset.lat), lng = parseFloat(el.dataset.lng), has = !isNaN(lat) && !isNaN(lng), pick = el.dataset.pick === '1';
  const map = L.map(el).setView(has ? [lat, lng] : [20.59, 78.96], has ? 13 : 4);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap contributors', maxZoom: 19 }).addTo(map);
  if (!pick) { if (has) L.circle([lat, lng], { radius: 600, color: '#8B5CF6' }).addTo(map); return; }
  let marker; const set = (a, b) => {
    marker ? marker.setLatLng([a, b]) : (marker = L.marker([a, b]).addTo(map));
    document.getElementById('lat').value = a.toFixed(6); document.getElementById('lng').value = b.toFixed(6);
  };
  if (has) set(lat, lng);
  map.on('click', e => set(e.latlng.lat, e.latlng.lng));
  document.getElementById('search-btn')?.addEventListener('click', async () => {
    const q = document.getElementById('place-search').value.trim(); if (!q) return;
    try {
      const r = await (await fetch('https://nominatim.openstreetmap.org/search?format=json&limit=1&q=' + encodeURIComponent(q))).json();
      if (r[0]) { map.setView([+r[0].lat, +r[0].lon], 14); set(+r[0].lat, +r[0].lon); } else alert('No match found. Click the map to choose a spot.');
    } catch (e) { alert('Search unavailable. Click the map to choose a spot.'); }
  });
  document.getElementById('locate-btn')?.addEventListener('click', () => {   // only on explicit click
    navigator.geolocation?.getCurrentPosition(p => { map.setView([p.coords.latitude, p.coords.longitude], 15); set(p.coords.latitude, p.coords.longitude); }, () => alert('Location permission denied.'));
  });
})();
