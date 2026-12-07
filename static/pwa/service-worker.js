/* No Cache API use: private household pages, API responses, and sign-in state
   always go to the network and are never persisted by this worker. */
self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET' || new URL(request.url).origin !== self.location.origin) return;
  event.respondWith(fetch(request, { cache: 'no-store' }));
});
