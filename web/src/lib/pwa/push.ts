import * as rest from '$lib/api/rest';

const VAPID_KEY_STORAGE = 'bark-vapid-public-key';

export async function getVapidPublicKey(): Promise<string | null> {
	const cached = localStorage.getItem(VAPID_KEY_STORAGE);
	if (cached) return cached;
	try {
		const res = await fetch('/push/vapid-public-key');
		if (!res.ok) return null;
		const data = (await res.json()) as { public_key?: string; publicKey?: string };
		const key = data.public_key ?? data.publicKey;
		if (key) {
			localStorage.setItem(VAPID_KEY_STORAGE, key);
			return key;
		}
	} catch {
		// backend may not expose key yet
	}
	return null;
}

function urlBase64ToUint8Array(base64String: string): Uint8Array {
	const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
	const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
	const raw = atob(base64);
	const output = new Uint8Array(raw.length);
	for (let i = 0; i < raw.length; ++i) output[i] = raw.charCodeAt(i);
	return output;
}

export async function subscribeToPush(): Promise<PushSubscription | null> {
	if (!('serviceWorker' in navigator) || !('PushManager' in window)) return null;

	const registration = await navigator.serviceWorker.getRegistration();
	if (!registration) return null;

	const permission = await Notification.requestPermission();
	if (permission !== 'granted') return null;

	const vapidKey = await getVapidPublicKey();
	if (!vapidKey) return null;

	const existing = await registration.pushManager.getSubscription();
	if (existing) {
		await rest.subscribePush(existing.toJSON());
		return existing;
	}

	const subscription = await registration.pushManager.subscribe({
		userVisibleOnly: true,
		applicationServerKey: urlBase64ToUint8Array(vapidKey) as BufferSource
	});
	await rest.subscribePush(subscription.toJSON());
	return subscription;
}

export async function unsubscribeFromPush(): Promise<void> {
	if (!('serviceWorker' in navigator)) return;
	const registration = await navigator.serviceWorker.getRegistration();
	if (!registration) return;
	const sub = await registration.pushManager.getSubscription();
	if (sub) {
		const endpoint = sub.endpoint;
		await sub.unsubscribe();
		await rest.unsubscribePush(endpoint).catch(() => {});
	}
}

export async function updateBadge(count: number): Promise<void> {
	if (!('setAppBadge' in navigator)) return;
	try {
		if (count > 0) {
			await navigator.setAppBadge(count);
		} else {
			await navigator.clearAppBadge();
		}
	} catch {
		// badge API unsupported
	}
}

export function isPushSupported(): boolean {
	return typeof window !== 'undefined' && 'PushManager' in window && 'serviceWorker' in navigator;
}
