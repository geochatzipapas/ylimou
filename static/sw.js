// ΎληΜου – service worker: ειδοποιήσεις push και σελίδα «χωρίς σύνδεση».
const CACHE = 'ylimou-v1';
const OFFLINE = '/static/offline.html';

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll([OFFLINE, '/static/icon-192.png'])).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
// Πάντα από το δίκτυο (τα δεδομένα αλλάζουν συνέχεια)· χωρίς σύνδεση εμφανίζεται μια φιλική σελίδα.
self.addEventListener('fetch', e => {
  if (e.request.mode === 'navigate') {
    e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
  }
});
self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = {title: e.data && e.data.text()}; }
  e.waitUntil(self.registration.showNotification(d.title || 'ΎληΜου', {
    body: d.body || '', icon: '/static/icon-192.png', badge: '/static/icon-192.png',
    data: {url: d.url || '/'}, tag: d.url || undefined, renotify: !!d.url, lang: 'el'
  }));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL(e.notification.data && e.notification.data.url || '/', self.location.origin).href;
  e.waitUntil(clients.matchAll({type: 'window', includeUncontrolled: true}).then(list => {
    for (const c of list) { if (c.url === url && 'focus' in c) return c.focus(); }
    for (const c of list) { if ('navigate' in c) return c.navigate(url).then(w => w && w.focus()); }
    return clients.openWindow(url);
  }));
});
