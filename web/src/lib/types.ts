export type ConnectionState = 'connected' | 'reconnecting' | 'offline';

export type TurnPhase = 'idle' | 'thinking' | 'streaming';

export type AuthState = 'checking' | 'paired' | 'needs_pairing' | 'error';

export type MessageStatus = 'queued' | 'offline-queued';

export interface Thread {
	id: string;
	title: string;
	summary?: string;
	updated_at?: string;
	is_active?: boolean;
	/** Optimistic thread awaiting server confirmation. */
	creating?: boolean;
}

export type ArtifactKind = 'terminal' | 'markdown' | 'html' | 'text' | 'image' | 'file';
export type ArtifactStatus = 'live' | 'ended' | 'static';

export interface ArtifactRef {
	artifactId: string;
	version: number;
	kind: string;
	title: string;
}

export interface Artifact {
	id: string;
	kind: ArtifactKind;
	title: string;
	status: ArtifactStatus;
	body: string;
	url: string | null;
	mime: string | null;
	sessionId: string | null;
	project: string | null;
	version: number;
	pinned: boolean;
	createdAt: string;
	updatedAt: string;
}

export interface ArtifactVersionMeta {
	version: number;
	author: string;
	createdAt: string;
}

export interface ChatMessage {
	id: string;
	role: 'user' | 'assistant';
	content: string;
	created_at?: string;
	streaming?: boolean;
	status?: MessageStatus;
	parent_id?: string | null;
	sibling_ids?: string[];
	attachments?: Attachment[];
	/** Web stage artifact from present_content (reopenable in chat). */
	stage?: Omit<StageContent, 'id' | 'source'>;
	/** Thread-scoped artifact reference (new messages). */
	artifactRef?: ArtifactRef;
	/** Per-turn OpenRouter/provider metadata (debug mode). */
	llmDebug?: LlmDebug;
}

export interface LlmDebug {
	calls: LlmDebugCall[];
}

export type LlmDebugCall = Record<string, unknown> & {
	kind?: 'response' | 'request' | string;
	index?: number;
	model_name?: string;
	tool_calls?: Array<Record<string, unknown>>;
	tool_returns?: Array<Record<string, unknown>>;
	provider_details?: Record<string, unknown>;
};

export interface Attachment {
	url: string;
	name: string;
	mime: string;
}

export interface ApprovalRequest {
	id: string;
	description: string;
	expires_at?: string;
}

export interface StageContent {
	id: string;
	title?: string;
	kind?: string;
	body: string;
	url?: string;
	mime?: string;
	source?: 'artifact' | 'message' | 'stream';
	/** Live coding session id (kind=terminal). */
	sessionId?: string;
	/** Project folder name for terminal sessions. */
	project?: string;
}

export interface CodingSessionState {
	sessionId: string;
	project?: string;
	path?: string;
	/** Base64-encoded PTY output chunks. */
	output: string[];
	/** null while running; set on coding.exit. */
	exitCode: number | null;
}

export interface QueuedMessage {
	id: string;
	thread_id: string;
	text: string;
	attachments?: string[];
	created_at: number;
}

export interface QueuedOutbound {
	id: string;
	text: string;
	attachments?: string[];
	threadId: string;
}

export interface ToastState {
	message: string;
	id: number;
}

/** Optional turn/thread tags on server frames (Phase C backend). */
interface FrameTags {
	turn_id?: string;
	thread_id?: string;
}

export type ClientFrame =
	| { type: 'message'; thread_id: string; text: string; turn_id: string; attachments?: string[]; edit_of?: string }
	| { type: 'turn.cancel'; turn_id: string }
	| { type: 'approval.resolve'; id: string; approved: boolean }
	| { type: 'thread.switch'; thread_id: string }
	| { type: 'thread.merge'; source_id: string; target_id: string }
	| { type: 'coding.input'; session_id: string; data: string }
	| { type: 'coding.resize'; session_id: string; cols: number; rows: number }
	| { type: 'coding.stop'; session_id: string }
	| { type: 'coding.attach'; session_id: string }
	| { type: 'coding.restart'; artifact_id: string; prompt?: string }
	| { type: 'artifact.edit'; artifact_id: string; body: string }
	| { type: 'artifact.rename'; artifact_id: string; title: string }
	| { type: 'artifact.delete'; artifact_id: string }
	| { type: 'artifact.pin'; artifact_id: string; pinned: boolean };

export type ServerFrame =
	| ({ type: 'status'; text: string } & FrameTags)
	| ({ type: 'text.delta'; text: string } & FrameTags)
	| ({ type: 'text.done'; message_id: string; llm_debug?: LlmDebug } & FrameTags)
	| ({ type: 'user.saved'; message_id: string } & FrameTags)
	| ({ type: 'turn.start'; turn_id: string; thread_id: string })
	| ({ type: 'turn.done'; turn_id: string; message_id: string; cancelled?: boolean } & FrameTags)
	| ({ type: 'artifact'; id: string; kind: string; body: string; title?: string; url?: string; mime?: string } & FrameTags)
	| ({ type: 'artifact.created'; artifact: ArtifactWire; message_id: string; turn_id: string; thread_id: string })
	| ({
			type: 'artifact.updated';
			artifact: ArtifactWire;
			author: 'agent' | 'user';
			message_id: string | null;
			turn_id: string | null;
			thread_id: string;
	  })
	| ({
			type: 'artifact.status';
			artifact_id: string;
			status: ArtifactStatus;
			body: string | null;
			thread_id: string;
	  })
	| ({ type: 'artifact.deleted'; artifact_id: string; thread_id: string })
	| ({ type: 'approval.request'; id: string; description: string; expires_at?: string })
	| ({ type: 'files'; items: Attachment[] } & FrameTags)
	| ({ type: 'thread.suggest'; reason: string })
	| ({ type: 'thread.switched'; thread_id: string })
	| ({ type: 'thread.named'; thread_id: string; title: string })
	| ({ type: 'reminder'; text: string })
	| ({ type: 'error'; text: string })
	| ({ type: 'coding.started'; session_id: string; project: string; path: string })
	| ({ type: 'coding.output'; session_id: string; data: string })
	| ({ type: 'coding.exit'; session_id: string; code: number });

export const TOOL_STATUS: Record<string, string> = {
	web_search: '🔍 Searching the web…',
	firecrawl_fetch: '🕸 Fetching page…',
	search_images: '🖼 Searching for a photo…',
	fetch_image: '🖼 Downloading image…',
	delegate_research: '🔬 Running research…',
	remember: '💾 Saving to memory…',
	recall: '🧠 Recalling memories…',
	recall_conversation: '💬 Searching past conversations…',
	run_bash: '🖥 Running command…',
	run_python: '🐍 Running script…',
	generate_image: '🎨 Generating image…',
	send_file: '📎 Sending file…',
	create_artifact: '📄 Publishing to stage…',
	update_artifact: '📄 Updating stage…',
	read_artifact: '📄 Reading stage…',
	attach_buttons: '🔘 Building buttons…',
	send_gmail: '📧 Preparing email…',
	create_github_issue: '📝 Creating issue…',
	create_github_pull_request: '🔀 Creating PR…',
	open_browser: '🌐 Opening browser…',
	list_skills: '📚 Listing skills…',
	read_skill: '📖 Loading skill…',
	create_skill: '✍️ Saving skill…'
};

/** Derive a human title for a message artifact: first heading, else first line. */
export function deriveArtifactTitle(content: string): string {
	const heading = content.match(/^#{1,6}\s+(.+)$/m);
	const raw = (heading?.[1] ?? content.trim().split('\n')[0] ?? '').trim() || 'Reply';
	return raw.length > 64 ? `${raw.slice(0, 64)}…` : raw;
}

export function isImageMime(mime?: string): boolean {
	return !!mime?.startsWith('image/');
}

export function isPdfMime(mime?: string): boolean {
	return mime === 'application/pdf' || mime === 'application/x-pdf';
}

export function isVideoMime(mime?: string): boolean {
	return !!mime?.startsWith('video/');
}

export function isAudioMime(mime?: string): boolean {
	return !!mime?.startsWith('audio/');
}

export function isTextMime(mime?: string): boolean {
	if (!mime) return false;
	return mime.startsWith('text/') || mime === 'application/json' || mime === 'application/xml';
}

export function isHtmlMime(mime?: string): boolean {
	return mime?.toLowerCase() === 'text/html';
}

const IMAGE_EXTENSIONS = /\.(avif|bmp|gif|ico|jpe?g|png|svg|webp)$/i;
const PDF_EXTENSIONS = /\.pdf$/i;
const VIDEO_EXTENSIONS = /\.(mp4|m4v|mov|webm|ogv)$/i;
const AUDIO_EXTENSIONS = /\.(mp3|m4a|ogg|wav|flac|aac)$/i;
const HTML_EXTENSIONS = /\.html?$/i;
const TEXT_EXTENSIONS = /\.(txt|md|markdown|json|xml|csv|log|ya?ml|toml|css|js|ts|py|sh)$/i;

function extensionFromUrl(url: string): string {
	const path = url.split('?')[0]?.split('#')[0] ?? '';
	const dot = path.lastIndexOf('.');
	return dot >= 0 ? path.slice(dot).toLowerCase() : '';
}

export type StageView =
	| 'image'
	| 'pdf'
	| 'video'
	| 'audio'
	| 'text'
	| 'html'
	| 'markdown'
	| 'download'
	| 'terminal';

function isHtmlStage(
	content: Pick<StageContent, 'kind' | 'mime' | 'url' | 'body'>
): boolean {
	const mime = content.mime?.toLowerCase();
	const kind = content.kind?.toLowerCase();
	if (kind === 'html' || kind === 'text/html' || isHtmlMime(mime)) return true;
	if (content.url && HTML_EXTENSIONS.test(extensionFromUrl(content.url))) return true;
	const head = content.body?.trimStart().slice(0, 256).toLowerCase() ?? '';
	if (!content.url && (head.startsWith('<!doctype html') || head.startsWith('<html'))) {
		return true;
	}
	return false;
}

/** Resolve session id for a terminal stage artifact. */
export function terminalSessionId(content: Pick<StageContent, 'sessionId' | 'body'>): string {
	return content.sessionId?.trim() || content.body.trim();
}

/** Pick the correct stage renderer for an artifact or staged message. */
export function resolveStageView(
	content: Pick<StageContent, 'kind' | 'mime' | 'url' | 'body'>
): StageView {
	const mime = content.mime?.toLowerCase();
	const kind = content.kind?.toLowerCase();
	if (kind === 'terminal') return 'terminal';
	const ext = content.url ? extensionFromUrl(content.url) : '';

	if (content.url) {
		if (isImageMime(mime) || kind === 'image' || IMAGE_EXTENSIONS.test(ext)) return 'image';
		if (isPdfMime(mime) || kind === 'pdf' || PDF_EXTENSIONS.test(ext)) return 'pdf';
		if (isVideoMime(mime) || kind === 'video' || VIDEO_EXTENSIONS.test(ext)) return 'video';
		if (isAudioMime(mime) || kind === 'audio' || AUDIO_EXTENSIONS.test(ext)) return 'audio';
		if (isHtmlStage(content)) return 'html';
		if (isTextMime(mime) || kind === 'text' || TEXT_EXTENSIONS.test(ext)) return 'text';
		return 'download';
	}

	if (content.body?.trim()) {
		if (isHtmlStage(content)) return 'html';
		return 'markdown';
	}
	return 'download';
}

export function stageContentFromAttachment(attachment: Attachment, title?: string): StageContent {
	return {
		id: attachment.url,
		title: title ?? attachment.name,
		kind: resolveStageView({ mime: attachment.mime, url: attachment.url, body: '' }),
		body: '',
		url: attachment.url,
		mime: attachment.mime,
		source: 'message'
	};
}

export function shouldAutoExpandToStage(content: string): boolean {
	if (content.length > 2000) return true;
	return /```/.test(content);
}

/** Snake_case artifact payload from REST / WS. */
export interface ArtifactWire {
	id: string;
	kind: ArtifactKind;
	title: string;
	status: ArtifactStatus;
	body: string;
	url: string | null;
	mime: string | null;
	session_id: string | null;
	project: string | null;
	version: number;
	pinned: boolean;
	created_at: string;
	updated_at: string;
}

export function mapArtifact(wire: ArtifactWire): Artifact {
	return {
		id: wire.id,
		kind: wire.kind,
		title: wire.title,
		status: wire.status,
		body: wire.body,
		url: wire.url,
		mime: wire.mime,
		sessionId: wire.session_id,
		project: wire.project,
		version: wire.version,
		pinned: wire.pinned,
		createdAt: wire.created_at,
		updatedAt: wire.updated_at
	};
}

export function sortArtifacts(artifacts: Artifact[]): Artifact[] {
	return [...artifacts].sort((a, b) => {
		if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
		return new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime();
	});
}

export function artifactToStageContent(artifact: Artifact): StageContent {
	return {
		id: artifact.id,
		title: artifact.title,
		kind: artifact.kind,
		body: artifact.body,
		url: artifact.url ?? undefined,
		mime: artifact.mime ?? undefined,
		sessionId: artifact.sessionId ?? undefined,
		project: artifact.project ?? undefined,
		source: 'artifact'
	};
}

export function artifactKindIcon(kind: string): string {
	switch (kind) {
		case 'terminal':
			return 'terminal';
		case 'markdown':
			return 'article';
		case 'html':
			return 'web';
		case 'text':
			return 'description';
		case 'image':
			return 'image';
		case 'file':
			return 'draft';
		default:
			return 'article';
	}
}

export function formatArtifactAuthor(author: string): string {
	return author === 'user' ? 'you' : 'bark';
}

export function formatRelativeTime(iso?: string): string {
	if (!iso) return '';
	const date = new Date(iso);
	const diff = Date.now() - date.getTime();
	const minutes = Math.floor(diff / 60000);
	if (minutes < 1) return 'now';
	if (minutes < 60) return `${minutes}m`;
	const hours = Math.floor(minutes / 60);
	if (hours < 24) return `${hours}h`;
	const days = Math.floor(hours / 24);
	if (days < 7) return `${days}d`;
	return date.toLocaleDateString();
}
