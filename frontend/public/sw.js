// MarketMind alerts (Web Push). Shows the alert and opens the right page when it is tapped.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch { d = { title: "MarketMind", body: event.data ? event.data.text() : "" }; }
  const link = typeof d.link === "string" && d.link.startsWith("/") ? d.link : "/app";
  event.waitUntil(self.registration.showNotification(d.title || "MarketMind", {
    body: d.body || "", tag: d.tag || undefined, icon: "/icon.svg", badge: "/icon.svg", data: { link },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const link = (event.notification.data && event.notification.data.link) || "/app";
  event.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of all) {
      if (new URL(c.url).origin === self.location.origin) { await c.focus(); return c.navigate(link); }
    }
    return self.clients.openWindow(link);
  })());
});
