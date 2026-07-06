/// <reference types="@vite-pwa/sveltekit/info" />
/// <reference lib="webworker" />

import { clientsClaim } from 'workbox-core';
import { precacheAndRoute } from 'workbox-precaching';
import { registerRoute } from 'workbox-routing';
import { NetworkFirst, NetworkOnly, StaleWhileRevalidate } from 'workbox-strategies';

declare const self: ServiceWorkerGlobalScope & {
	__WB_MANIFEST: Array<{ url: string; revision: string | null }>;
};

precacheAndRoute(self.__WB_MANIFEST);

registerRoute(
	({ url }) => url.pathname.startsWith('/files/'),
	new NetworkOnly()
);

registerRoute(
	({ request }) => request.mode === 'navigate',
	new NetworkFirst({ cacheName: 'bark-html', networkTimeoutSeconds: 5 })
);

registerRoute(
	({ request, url }) =>
		!url.pathname.startsWith('/files/') &&
		(request.destination === 'script' ||
			request.destination === 'style' ||
			request.destination === 'font' ||
			request.destination === 'image'),
	new StaleWhileRevalidate({ cacheName: 'bark-assets' })
);

self.skipWaiting();
clientsClaim();

self.addEventListener('push', (event) => {
	const data = event.data?.json() as
		| { type?: string; id?: string; description?: string; text?: string; reason?: string }
		| undefined;

	if (!data) return;

	let title = 'Bark';
	let body = '';
	const actions: NotificationAction[] = [];

	if (data.type === 'approval' && data.id) {
		title = 'Approval needed';
		body = data.description ?? 'Bark needs your approval';
		actions.push(
			{ action: 'approve', title: 'Approve' },
			{ action: 'deny', title: 'Deny' }
		);
	} else if (data.type === 'reminder') {
		title = 'Reminder';
		body = data.text ?? '';
	} else if (data.type === 'thread_suggest') {
		title = 'New topic?';
		body = data.reason ?? 'This seems like a new topic.';
	} else {
		body = data.text ?? data.description ?? '';
	}

	event.waitUntil(
		self.registration.showNotification(title, {
			body,
			tag: data.id ?? `bark-${Date.now()}`,
			data,
			actions,
			icon: '/icons/icon-192.png',
			badge: '/icons/icon-192.png'
		})
	);
});

async function resolveApproval(id: string, approved: boolean): Promise<void> {
	await fetch(`/approval/${id}/resolve`, {
		method: 'POST',
		credentials: 'include',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ approved })
	});
}

self.addEventListener('notificationclick', (event) => {
	event.notification.close();
	const data = event.notification.data as { type?: string; id?: string } | undefined;

	event.waitUntil(
		(async () => {
			if (data?.type === 'approval' && data.id) {
				if (event.action === 'approve') {
					await resolveApproval(data.id, true);
					return;
				}
				if (event.action === 'deny') {
					await resolveApproval(data.id, false);
					return;
				}
			}

			const clients = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
			for (const client of clients) {
				if ('focus' in client) {
					await client.focus();
					return;
				}
			}
			await self.clients.openWindow('/');
		})()
	);
});

self.addEventListener('sync', (event) => {
	if (event.tag === 'bark-outbound-sync') {
		event.waitUntil(
			(async () => {
				// Stub: client-side flush happens on reconnect via offline-queue.ts
				const clients = await self.clients.matchAll({ type: 'window' });
				for (const client of clients) {
					client.postMessage({ type: 'flush-offline-queue' });
				}
			})()
		);
	}
});
