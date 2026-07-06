import { openDB, type DBSchema, type IDBPDatabase } from 'idb';
import type { QueuedMessage } from '$lib/types';

interface BarkDB extends DBSchema {
	'offline-queue': {
		key: string;
		value: QueuedMessage;
		indexes: { 'by-created': number };
	};
}

const DB_NAME = 'bark-offline';
const DB_VERSION = 1;
const STORE = 'offline-queue';

let dbPromise: Promise<IDBPDatabase<BarkDB>> | null = null;

function getDb() {
	if (!dbPromise) {
		dbPromise = openDB<BarkDB>(DB_NAME, DB_VERSION, {
			upgrade(db) {
				const store = db.createObjectStore(STORE, { keyPath: 'id' });
				store.createIndex('by-created', 'created_at');
			}
		});
	}
	return dbPromise;
}

export async function enqueueMessage(message: Omit<QueuedMessage, 'id' | 'created_at'>): Promise<QueuedMessage> {
	const entry: QueuedMessage = {
		...message,
		id: crypto.randomUUID(),
		created_at: Date.now()
	};
	const db = await getDb();
	await db.put(STORE, entry);
	await registerBackgroundSync();
	return entry;
}

export async function listQueuedMessages(): Promise<QueuedMessage[]> {
	const db = await getDb();
	return db.getAllFromIndex(STORE, 'by-created');
}

export async function removeQueuedMessage(id: string): Promise<void> {
	const db = await getDb();
	await db.delete(STORE, id);
}

export async function flushQueue(send: (msg: QueuedMessage) => Promise<boolean>): Promise<number> {
	const queued = await listQueuedMessages();
	let flushed = 0;
	for (const msg of queued) {
		const ok = await send(msg);
		if (!ok) break;
		await removeQueuedMessage(msg.id);
		flushed += 1;
	}
	return flushed;
}

async function registerBackgroundSync(): Promise<void> {
	if (!('serviceWorker' in navigator)) return;
	try {
		const reg = await navigator.serviceWorker.ready;
		if ('sync' in reg) {
			await (reg as ServiceWorkerRegistration & { sync: { register: (tag: string) => Promise<void> } }).sync.register(
				'bark-outbound-sync'
			);
		}
	} catch {
		// Background Sync unsupported or registration failed
	}
}

export function bindOnlineFlush(send: (msg: QueuedMessage) => Promise<boolean>): () => void {
	if (typeof window === 'undefined') return () => {};

	const handler = () => {
		void flushQueue(send);
	};

	window.addEventListener('online', handler);
	return () => window.removeEventListener('online', handler);
}
