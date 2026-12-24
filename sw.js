// Lets ABC Balloon Pop open without internet. The page itself saves the files
// (saveOffline in abc-balloon-pop.html); this only hands them back.
// Every game on eric-birdsall.github.io shares one set of caches, so only ever touch CACHE.
const CACHE = 'abc-balloon-pop';
const FONTS = ['https://fonts.googleapis.com', 'https://fonts.gstatic.com'];

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

const saved = async (req, opts) => (await caches.open(CACHE)).match(req, opts);

// The page: the newest one when online, the saved one when offline or the connection is hopeless.
async function page(req) {
  const url = new URL(req.url);
  const name = url.pathname.endsWith('/abc-balloon-pop.html') ? 'abc-balloon-pop.html' : './';
  const net = fetch(url.href, { cache: 'no-cache' });
  net.catch(() => {});
  try {
    const r = await Promise.race([net, new Promise((_, no) => setTimeout(no, 3000, new Error('slow')))]);
    if (r.ok) return r;
  } catch (e) {}
  return (await saved(name)) || net;
}

self.addEventListener('fetch', e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== 'GET' || req.cache === 'reload') return; // 'reload' is saveOffline downloading
  if (req.mode === 'navigate') {
    if (/\/(index\.html|abc-balloon-pop\.html)?$/.test(url.pathname)) e.respondWith(page(req));
  } else if (url.origin === location.origin || FONTS.includes(url.origin)) {
    e.respondWith(saved(req).then(r => r || fetch(req)));
  }
});
