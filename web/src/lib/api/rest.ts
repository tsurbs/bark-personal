import type { Artifact, ArtifactVersionMeta, ArtifactWire, Attachment, ChatMessage, LlmDebug, Thread } from '$lib/types';
import { mapArtifact } from '$lib/types';

const JSON_HEADERS = { 'Content-Type': 'application/json' };

const fetchOpts: RequestInit = { credentials: 'include' };

/** Thrown when the Bark API is not reachable (proxy/network/5xx). */
export class BackendUnreachableError extends Error {
	constructor(cause?: unknown) {
		super('Backend unreachable');
		this.name = 'BackendUnreachableError';
		this.cause = cause;
	}
}

export function isBackendUnreachable(error: unknown): boolean {
	return error instanceof BackendUnreachableError;
}

interface ApiThread {
	thread_id: string;
	title: string;
	summary?: string | null;
	last_activity?: string | null;
	is_active?: boolean;
}

function mapThread(api: ApiThread): Thread {
	return {
		id: api.thread_id,
		title: api.title,
		summary: api.summary ?? undefined,
		updated_at: api.last_activity ?? undefined,
		is_active: api.is_active
	};
}

function isGatewayError(status: number): boolean {
	return status === 502 || status === 503 || status === 504;
}

async function apiFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
	try {
		return await fetch(input, init);
	} catch (error) {
		throw new BackendUnreachableError(error);
	}
}

async function handleResponse<T>(response: Response): Promise<T> {
	if (!response.ok) {
		if (isGatewayError(response.status)) {
			throw new BackendUnreachableError(response.statusText);
		}
		const text = await response.text().catch(() => response.statusText);
		throw new Error(text || `Request failed (${response.status})`);
	}
	if (response.status === 204) return undefined as T;
	return response.json() as Promise<T>;
}

export async function listThreads(): Promise<{ threads: Thread[]; activeThreadId: string }> {
	const data = await handleResponse<{ threads: ApiThread[]; active_thread_id: string }>(
		await apiFetch('/threads', fetchOpts)
	);
	return {
		threads: (data.threads ?? []).map(mapThread),
		activeThreadId: data.active_thread_id
	};
}

export async function createThread(): Promise<Thread> {
	const data = await handleResponse<{ thread_id: string }>(
		await apiFetch('/threads', { ...fetchOpts, method: 'POST', headers: JSON_HEADERS, body: '{}' })
	);
	return { id: data.thread_id, title: 'New thread', is_active: true };
}

export async function switchThread(threadId: string): Promise<void> {
	await handleResponse(
		await apiFetch(`/threads/${threadId}/switch`, {
			...fetchOpts,
			method: 'POST',
			headers: JSON_HEADERS,
			body: '{}'
		})
	);
}

export async function updateThread(threadId: string, title: string): Promise<Thread> {
	const data = await handleResponse<ApiThread>(
		await apiFetch(`/threads/${threadId}`, {
			...fetchOpts,
			method: 'PATCH',
			headers: JSON_HEADERS,
			body: JSON.stringify({ title })
		})
	);
	return mapThread(data);
}

export async function deleteThread(
	threadId: string,
	keepContext: boolean
): Promise<{ activeThreadId: string; createdNewThread: boolean }> {
	const data = await handleResponse<{
		active_thread_id: string;
		created_new_thread: boolean;
	}>(
		await apiFetch(`/threads/${threadId}`, {
			...fetchOpts,
			method: 'DELETE',
			headers: JSON_HEADERS,
			body: JSON.stringify({ keep_context: keepContext })
		})
	);
	return {
		activeThreadId: data.active_thread_id,
		createdNewThread: data.created_new_thread
	};
}

export async function mergeThreads(sourceId: string, targetId: string): Promise<void> {
	await handleResponse(
		await apiFetch('/threads/merge', {
			...fetchOpts,
			method: 'POST',
			headers: JSON_HEADERS,
			body: JSON.stringify({ query: sourceId })
		})
	);
}

function mapMessage(raw: Record<string, unknown>): ChatMessage {
	const artifactRef = raw.artifact_ref as
		| { artifact_id: string; version: number; kind: string; title: string }
		| undefined;
	const llmDebug = raw.llm_debug as LlmDebug | undefined;
	const msg = raw as unknown as ChatMessage;
	return {
		...msg,
		artifactRef: artifactRef
			? {
					artifactId: artifactRef.artifact_id,
					version: artifactRef.version,
					kind: artifactRef.kind,
					title: artifactRef.title
				}
			: undefined,
		llmDebug: llmDebug?.calls?.length ? { calls: llmDebug.calls } : undefined
	};
}

export async function listThreadArtifacts(threadId: string): Promise<Artifact[]> {
	const data = await handleResponse<{ items: ArtifactWire[] }>(
		await apiFetch(`/threads/${threadId}/artifacts`, fetchOpts)
	);
	return (data.items ?? []).map(mapArtifact);
}

export async function getArtifact(
	artifactId: string
): Promise<{ artifact: Artifact; versions: ArtifactVersionMeta[] }> {
	const data = await handleResponse<{
		artifact: ArtifactWire;
		versions: { version: number; author: string; created_at: string }[];
	}>(await apiFetch(`/artifacts/${artifactId}`, fetchOpts));
	return {
		artifact: mapArtifact(data.artifact),
		versions: (data.versions ?? []).map((v) => ({
			version: v.version,
			author: v.author,
			createdAt: v.created_at
		}))
	};
}

export async function getArtifactVersion(
	artifactId: string,
	version: number
): Promise<{ version: number; author: string; createdAt: string; body: string }> {
	const data = await handleResponse<{
		version: number;
		author: string;
		created_at: string;
		body: string;
	}>(await apiFetch(`/artifacts/${artifactId}/versions/${version}`, fetchOpts));
	return {
		version: data.version,
		author: data.author,
		createdAt: data.created_at,
		body: data.body
	};
}

export async function restartTerminalArtifact(artifactId: string, prompt = ''): Promise<Artifact> {
	const data = await handleResponse<{ artifact: ArtifactWire }>(
		await apiFetch(`/artifacts/${artifactId}/restart`, {
			...fetchOpts,
			method: 'POST',
			headers: JSON_HEADERS,
			body: JSON.stringify({ prompt })
		})
	);
	return mapArtifact(data.artifact);
}

export async function getMessages(threadId: string, since?: string): Promise<ChatMessage[]> {
	const params = since ? `?since=${encodeURIComponent(since)}` : '';
	const data = await handleResponse<{ messages: Record<string, unknown>[] }>(
		await apiFetch(`/threads/${threadId}/messages${params}`, fetchOpts)
	);
	return (data.messages ?? []).map(mapMessage);
}

export async function switchBranch(threadId: string, messageId: string): Promise<ChatMessage[]> {
	const data = await handleResponse<{ messages: Record<string, unknown>[] }>(
		await apiFetch(`/threads/${threadId}/branch`, {
			...fetchOpts,
			method: 'POST',
			headers: JSON_HEADERS,
			body: JSON.stringify({ message_id: messageId })
		})
	);
	return (data.messages ?? []).map(mapMessage);
}

export async function uploadFile(file: File): Promise<{ path: string; url?: string }> {
	const form = new FormData();
	form.append('file', file);
	return handleResponse(await apiFetch('/upload', { ...fetchOpts, method: 'POST', body: form }));
}

export async function pairAuth(code: string): Promise<{ ok: boolean; token?: string }> {
	return handleResponse(
		await apiFetch('/auth/pair', {
			...fetchOpts,
			method: 'POST',
			headers: JSON_HEADERS,
			body: JSON.stringify({ code })
		})
	);
}

export async function getSession(): Promise<{
	authenticated: boolean;
	chat_id?: string;
	token?: string;
}> {
	return handleResponse(await apiFetch('/auth/session', fetchOpts));
}

export async function resolveApproval(id: string, approved: boolean): Promise<void> {
	await handleResponse(
		await apiFetch(`/approval/${id}/resolve`, {
			...fetchOpts,
			method: 'POST',
			headers: JSON_HEADERS,
			body: JSON.stringify({ approved })
		})
	);
}

export async function subscribePush(subscription: PushSubscriptionJSON): Promise<void> {
	await handleResponse(
		await apiFetch('/push/subscribe', {
			...fetchOpts,
			method: 'POST',
			headers: JSON_HEADERS,
			body: JSON.stringify(subscription)
		})
	);
}

export async function unsubscribePush(endpoint: string): Promise<void> {
	await handleResponse(
		await apiFetch('/push/subscribe', {
			...fetchOpts,
			method: 'DELETE',
			headers: JSON_HEADERS,
			body: JSON.stringify({ endpoint })
		})
	);
}

export type { Attachment };
