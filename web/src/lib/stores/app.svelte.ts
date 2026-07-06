import { BarkWebSocket } from '$lib/api/ws';
import * as rest from '$lib/api/rest';
import { isBackendUnreachable } from '$lib/api/rest';
import { pairWithCode } from '$lib/api/auth';
import { bindOnlineFlush, enqueueMessage, flushQueue, listQueuedMessages } from '$lib/stores/offline-queue';
import type {
	ApprovalRequest,
	Artifact,
	ArtifactRef,
	Attachment,
	AuthState,
	ChatMessage,
	CodingSessionState,
	ConnectionState,
	LlmDebug,
	QueuedOutbound,
	ServerFrame,
	StageContent,
	Thread,
	ToastState,
	TurnPhase
} from '$lib/types';
import {
	artifactToStageContent,
	deriveArtifactTitle,
	mapArtifact,
	resolveStageView,
	shouldAutoExpandToStage,
	sortArtifacts,
	stageContentFromAttachment,
	terminalSessionId
} from '$lib/types';

export interface AppState {
	threads: Thread[];
	activeThreadId: string | null;
	messages: ChatMessage[];
	streamingText: string;
	statusText: string;
	connection: ConnectionState;
	approvalQueue: ApprovalRequest[];
	threadSuggestReason: string | null;
	stage: StageContent | null;
	stageOpen: boolean;
	artifacts: Artifact[];
	panes: StagePaneState[];
	focusedPane: number;
	stageRatio: number | null;
	paneRatio: number;
	unseenArtifactIds: Set<string>;
	attachments: Attachment[];
	offline: boolean;
	pendingApprovals: number;
	loadingMessages: boolean;
	creatingThread: boolean;
	optimisticThreadId: string | null;
	turnPhase: TurnPhase;
	outboundQueue: QueuedOutbound[];
	activeTurnId: string | null;
	queuedOfflineCount: number;
	connectivityLabel: string | null;
	toast: ToastState | null;
	authState: AuthState;
	codingSessions: Record<string, CodingSessionState>;
}

function createInitialState(): AppState {
	return {
		threads: [],
		activeThreadId: null,
		messages: [],
		streamingText: '',
		statusText: '',
		connection: 'offline',
		approvalQueue: [],
		threadSuggestReason: null,
		stage: null,
		stageOpen: false,
		artifacts: [],
		panes: [{ activeTabId: null }],
		focusedPane: 0,
		stageRatio: null,
		paneRatio: 0.5,
		unseenArtifactIds: new Set<string>(),
		attachments: [],
		offline: typeof navigator !== 'undefined' ? !navigator.onLine : false,
		pendingApprovals: 0,
		loadingMessages: false,
		creatingThread: false,
		optimisticThreadId: null,
		turnPhase: 'idle',
		outboundQueue: [],
		activeTurnId: null,
		queuedOfflineCount: 0,
		connectivityLabel: null,
		toast: null,
		authState: 'checking',
		codingSessions: {}
	};
}

function dedupeMessages(messages: ChatMessage[]): ChatMessage[] {
	const seen = new Set<string>();
	const unique: ChatMessage[] = [];
	for (const message of messages) {
		if (seen.has(message.id)) continue;
		seen.add(message.id);
		unique.push(message);
	}
	return unique;
}

function deriveConnectivityLabel(offline: boolean, connection: ConnectionState): string | null {
	if (offline) return 'Offline — messages will send when you\'re back';
	if (connection === 'reconnecting') return 'Reconnecting…';
	if (connection === 'offline') return 'Disconnected';
	return null;
}

export interface StagePaneState {
	activeTabId: string | null;
}

const STAGE_STORAGE_KEY = 'bark-stage';
const STAGE_RATIO_KEY = 'bark-stage-ratio';
const PANE_RATIO_KEY = 'bark-pane-ratio';

function clampStageRatio(ratio: number): number {
	return Math.max(0.3, Math.min(0.85, ratio));
}

function clampPaneRatio(ratio: number): number {
	return Math.max(0.2, Math.min(0.8, ratio));
}

function clearStageState(): void {
	if (typeof sessionStorage === 'undefined') return;
	sessionStorage.removeItem(STAGE_STORAGE_KEY);
}

class AppStore {
	state = $state<AppState>(createInitialState());
	private ws: BarkWebSocket | null = null;
	private unbindOnline: (() => void) | null = null;
	private wsToken: string | null = null;
	private bootstrapped = false;
	private toastTimer: ReturnType<typeof setTimeout> | null = null;
	private pendingEditUserId: string | null = null;
	private editTurnActive = false;

	init(): void {
		if (typeof window === 'undefined' || this.bootstrapped) return;
		this.bootstrapped = true;
		if (typeof localStorage !== 'undefined') {
			const stageRatioRaw = localStorage.getItem(STAGE_RATIO_KEY);
			if (stageRatioRaw !== null) {
				const parsed = parseFloat(stageRatioRaw);
				if (!Number.isNaN(parsed)) {
					this.state.stageRatio = clampStageRatio(parsed);
				}
			}
			const paneRatioRaw = localStorage.getItem(PANE_RATIO_KEY);
			if (paneRatioRaw !== null) {
				const parsed = parseFloat(paneRatioRaw);
				if (!Number.isNaN(parsed)) {
					this.state.paneRatio = clampPaneRatio(parsed);
				}
			}
		}
		this.updateConnectivity();
		void this.bootstrap();
		this.unbindOnline = bindOnlineFlush((msg) => this.sendQueued(msg));

		window.addEventListener('online', () => {
			this.state.offline = false;
			this.updateConnectivity();
		});
		window.addEventListener('offline', () => {
			this.state.offline = true;
			this.updateConnectivity();
		});

		if ('serviceWorker' in navigator) {
			navigator.serviceWorker.addEventListener('message', (event) => {
				if (event.data?.type === 'flush-offline-queue') {
					void flushQueue((msg) => this.sendQueued(msg)).then(() => this.refreshQueuedOfflineCount());
				}
			});
		}
	}

	private updateConnectivity(): void {
		this.state.connectivityLabel = deriveConnectivityLabel(this.state.offline, this.state.connection);
	}

	showToast(message: string): void {
		if (this.toastTimer) clearTimeout(this.toastTimer);
		this.state.toast = { message, id: Date.now() };
		this.toastTimer = setTimeout(() => {
			this.state.toast = null;
			this.toastTimer = null;
		}, 4000);
	}

	private async bootstrap(): Promise<void> {
		const authed = await this.ensureAuth();
		if (!authed) return;

		await this.refreshQueuedOfflineCount();
		await this.refreshThreads();

		if (this.state.threads.length === 0) {
			await this.newThread();
		}

		this.ws?.disconnect();
		this.ws = new BarkWebSocket({
			token: this.wsToken,
			onFrame: (frame) => this.handleFrame(frame),
			onConnectionChange: (connection) => {
				this.state.connection = connection;
				this.updateConnectivity();
				if (connection === 'connected') {
					if (this.state.activeThreadId) {
						this.ws?.send({ type: 'thread.switch', thread_id: this.state.activeThreadId });
					}
					this.attachOpenTerminalStage();
					void this.refreshQueuedOfflineCount();
					void flushQueue((msg) => this.sendQueued(msg)).then(() => this.refreshQueuedOfflineCount());
				}
			}
		});
		this.ws.connect();
	}

	private async ensureAuth(): Promise<boolean> {
		this.state.authState = 'checking';
		try {
			const session = await rest.getSession();
			if (session.authenticated && session.token) {
				this.wsToken = session.token;
				this.state.authState = 'paired';
				return true;
			}
		} catch (error) {
			if (isBackendUnreachable(error)) {
				this.state.authState = 'error';
				return false;
			}
		}

		if (!import.meta.env.PROD) {
			try {
				const paired = await rest.pairAuth('dev');
				if (paired.token) {
					this.wsToken = paired.token;
					this.state.authState = 'paired';
					return true;
				}
			} catch (error) {
				if (isBackendUnreachable(error)) {
					this.state.authState = 'error';
					return false;
				}
			}
		}

		this.state.authState = 'needs_pairing';
		return false;
	}

	async retryAuth(): Promise<void> {
		this.state.authState = 'checking';
		const ok = await this.ensureAuth();
		if (ok) {
			await this.bootstrap();
		}
	}

	async submitPairingCode(code: string): Promise<boolean> {
		this.state.authState = 'checking';
		try {
			const result = await pairWithCode(code);
			if (!result.ok) {
				this.state.authState = 'needs_pairing';
				return false;
			}
			if (result.token) this.wsToken = result.token;
		} catch (error) {
			if (isBackendUnreachable(error)) {
				this.state.authState = 'error';
				return false;
			}
			this.state.authState = 'needs_pairing';
			return false;
		}
		if (!this.wsToken) {
			try {
				const session = await rest.getSession();
				if (session.token) this.wsToken = session.token;
			} catch {
				this.state.authState = 'error';
				return false;
			}
		}
		this.state.authState = 'paired';
		await this.bootstrap();
		return true;
	}

	destroy(): void {
		this.bootstrapped = false;
		this.ws?.disconnect();
		this.unbindOnline?.();
		if (this.toastTimer) clearTimeout(this.toastTimer);
	}

	async refreshQueuedOfflineCount(): Promise<void> {
		try {
			const queued = await listQueuedMessages();
			this.state.queuedOfflineCount = queued.length;
		} catch {
			this.state.queuedOfflineCount = 0;
		}
	}

	async refreshThreads(): Promise<void> {
		try {
			const { threads, activeThreadId } = await rest.listThreads();
			this.state.threads = threads;
			if (activeThreadId && !this.state.activeThreadId) {
				await this.switchThread(activeThreadId);
			}
		} catch {
			// backend may be unavailable during dev
		}
	}

	async switchThread(threadId: string): Promise<void> {
		if (this.state.creatingThread) return;

		this.state.loadingMessages = true;
		try {
			await rest.switchThread(threadId);
		} catch {
			// optimistic local switch if REST unavailable
		}
		this.state.activeThreadId = threadId;
		this.state.messages = [];
		this.state.streamingText = '';
		this.state.statusText = '';
		this.state.turnPhase = 'idle';
		this.state.activeTurnId = null;
		this.state.outboundQueue = [];
		this.state.stage = null;
		this.state.stageOpen = false;
		this.state.artifacts = [];
		this.state.panes = [{ activeTabId: null }];
		this.state.focusedPane = 0;
		this.state.unseenArtifactIds = new Set();
		this.state.threads = this.state.threads.map((t) => ({
			...t,
			is_active: t.id === threadId
		}));
		this.ws?.send({ type: 'thread.switch', thread_id: threadId });
		try {
			this.state.messages = await rest.getMessages(threadId);
			this.state.messages = dedupeMessages(this.state.messages);
		} catch {
			this.state.messages = [];
		}
		try {
			this.state.artifacts = sortArtifacts(await rest.listThreadArtifacts(threadId));
		} catch {
			this.state.artifacts = [];
		} finally {
			this.state.loadingMessages = false;
			this.restoreStageFromStorage(threadId);
		}
	}

	async newThread(): Promise<void> {
		const optimisticId = crypto.randomUUID();
		const optimistic: Thread = {
			id: optimisticId,
			title: 'New thread',
			is_active: true,
			creating: true
		};

		this.state.creatingThread = true;
		this.state.optimisticThreadId = optimisticId;
		this.state.threads = [
			optimistic,
			...this.state.threads.map((t) => ({ ...t, is_active: false, creating: false }))
		];
		this.state.activeThreadId = optimisticId;
		this.state.messages = [];
		this.state.streamingText = '';
		this.state.statusText = '';
		this.state.turnPhase = 'idle';
		this.state.activeTurnId = null;
		this.state.outboundQueue = [];
		this.state.artifacts = [];
		this.state.panes = [{ activeTabId: null }];
		this.state.focusedPane = 0;
		this.state.unseenArtifactIds = new Set();
		this.state.stage = null;
		this.state.stageOpen = false;

		try {
			const confirmed = await rest.createThread();
			this.state.threads = this.state.threads.map((t) =>
				t.id === optimisticId
					? { ...confirmed, is_active: true, creating: false }
					: { ...t, is_active: false }
			);
			this.state.activeThreadId = confirmed.id;
			this.state.optimisticThreadId = null;
			this.ws?.send({ type: 'thread.switch', thread_id: confirmed.id });
		} catch {
			this.state.threads = this.state.threads.filter((t) => t.id !== optimisticId);
			const prev = this.state.threads.find((t) => t.is_active) ?? this.state.threads[0];
			this.state.activeThreadId = prev?.id ?? null;
			this.state.optimisticThreadId = null;
			this.showToast('Could not create thread');
		} finally {
			this.state.creatingThread = false;
		}
	}

	dismissThreadSuggest(): void {
		this.state.threadSuggestReason = null;
	}

	acceptThreadSuggest(): void {
		this.state.threadSuggestReason = null;
		void this.newThread();
	}

	async renameThread(threadId: string, title: string): Promise<boolean> {
		const trimmed = title.trim();
		if (!trimmed) return false;
		try {
			const updated = await rest.updateThread(threadId, trimmed);
			this.state.threads = this.state.threads.map((t) =>
				t.id === threadId ? { ...t, title: updated.title } : t
			);
			return true;
		} catch {
			this.showToast('Could not rename thread');
			return false;
		}
	}

	async deleteThread(threadId: string, keepContext: boolean): Promise<boolean> {
		if (this.state.creatingThread) return false;
		try {
			const { activeThreadId, createdNewThread } = await rest.deleteThread(threadId, keepContext);
			this.state.threads = this.state.threads.filter((t) => t.id !== threadId);
			if (this.state.activeThreadId === threadId) {
				await this.switchThread(activeThreadId);
				if (createdNewThread) {
					await this.refreshThreads();
				}
			}
			this.showToast(keepContext ? 'Thread deleted — context kept in memory' : 'Thread deleted');
			return true;
		} catch {
			this.showToast('Could not delete thread');
			return false;
		}
	}

	private clampPaneIndex(paneIndex: number): number {
		return Math.max(0, Math.min(paneIndex, this.state.panes.length - 1));
	}

	private setPaneTab(paneIndex: number, tabId: string | null): void {
		const panes = [...this.state.panes];
		panes[paneIndex] = { activeTabId: tabId };
		this.state.panes = panes;
	}

	private persistPaneLayout(): void {
		if (typeof sessionStorage === 'undefined') return;
		const threadId = this.state.activeThreadId;
		if (!threadId) return;
		const panes = this.state.panes.map((pane) => {
			if (pane.activeTabId === 'preview') {
				const stage = this.state.stage;
				if (stage && this.state.messages.some((m) => m.id === stage.id)) {
					return `msg:${stage.id}`;
				}
				return null;
			}
			return pane.activeTabId;
		});
		sessionStorage.setItem(
			STAGE_STORAGE_KEY,
			JSON.stringify({ threadId, panes, focusedPane: this.state.focusedPane })
		);
	}

	private stageContentFromMessage(message: ChatMessage): StageContent | 'artifact' {
		if (message.artifactRef) return 'artifact';
		if (message.stage) {
			return {
				id: message.id,
				kind: message.stage.kind,
				title: message.stage.title,
				body: message.stage.body,
				url: message.stage.url,
				mime: message.stage.mime,
				sessionId: message.stage.sessionId,
				project: message.stage.project,
				source: 'artifact'
			};
		}
		const attachments = message.attachments ?? [];
		if (!message.content.trim() && attachments.length === 1) {
			return stageContentFromAttachment(attachments[0]!);
		}
		return {
			id: message.id,
			body: message.content,
			source: 'message',
			title: deriveArtifactTitle(message.content)
		};
	}

	private applyTerminalSideEffects(content: StageContent): void {
		if (resolveStageView(content) !== 'terminal') return;
		const sessionId = terminalSessionId(content);
		if (sessionId) {
			this.ensureCodingSession(sessionId, content.project ?? content.title);
			this.attachCodingSession(sessionId);
		}
	}

	private applyArtifactTerminalSideEffects(artifact: Artifact): void {
		if (artifact.kind === 'terminal' && artifact.sessionId) {
			this.ensureCodingSession(artifact.sessionId, artifact.project ?? artifact.title);
			this.attachCodingSession(artifact.sessionId);
		}
	}

	private resolveSavedPaneTab(entry: string | null): string | null {
		if (entry === null) return null;
		if (entry.startsWith('msg:')) {
			const messageId = entry.slice(4);
			const msg = this.state.messages.find((m) => m.id === messageId);
			if (!msg) return null;
			if (msg.artifactRef) {
				const id = msg.artifactRef.artifactId;
				return this.state.artifacts.some((a) => a.id === id) ? id : null;
			}
			this.state.stage = this.stageContentFromMessage(msg) as StageContent;
			return 'preview';
		}
		return this.state.artifacts.some((a) => a.id === entry) ? entry : null;
	}

	openStage(content: StageContent): void {
		this.state.stage = content;
		const target = this.clampPaneIndex(this.state.focusedPane);
		this.setPaneTab(target, 'preview');
		this.state.focusedPane = target;
		this.state.stageOpen = true;
		this.persistPaneLayout();
		this.applyTerminalSideEffects(content);
	}

	openArtifact(artifactId: string, paneIndex?: number): void {
		const artifact = this.state.artifacts.find((a) => a.id === artifactId);
		if (!artifact) return;
		const target = this.clampPaneIndex(paneIndex ?? this.state.focusedPane);
		this.setPaneTab(target, artifactId);
		this.state.focusedPane = target;
		this.state.stageOpen = true;
		this.markArtifactSeen(artifactId);
		this.persistPaneLayout();
		this.applyArtifactTerminalSideEffects(artifact);
	}

	openArtifactToSide(artifactId: string): void {
		const artifact = this.state.artifacts.find((a) => a.id === artifactId);
		if (!artifact) return;
		if (this.state.panes.length === 1) {
			this.state.panes = [this.state.panes[0]!, { activeTabId: null }];
		}
		this.setPaneTab(1, artifactId);
		this.state.focusedPane = 1;
		this.state.stageOpen = true;
		this.markArtifactSeen(artifactId);
		this.persistPaneLayout();
		this.applyArtifactTerminalSideEffects(artifact);
	}

	splitPane(): void {
		if (this.state.panes.length >= 2) return;
		const focused = this.state.panes[this.state.focusedPane] ?? this.state.panes[0]!;
		this.state.panes = [this.state.panes[0]!, { activeTabId: focused.activeTabId }];
		this.state.focusedPane = 1;
		this.persistPaneLayout();
	}

	closePane(paneIndex: number): void {
		if (paneIndex < 0 || paneIndex >= this.state.panes.length) return;
		if (this.state.panes.length === 2) {
			const remaining = paneIndex === 0 ? 1 : 0;
			this.state.panes = [this.state.panes[remaining]!];
			this.state.focusedPane = 0;
			this.persistPaneLayout();
			return;
		}
		if (paneIndex === 0) {
			this.closeStage();
		}
	}

	focusPane(paneIndex: number): void {
		if (paneIndex < 0 || paneIndex >= this.state.panes.length) return;
		this.state.focusedPane = paneIndex;
	}

	selectPreview(paneIndex?: number): void {
		if (!this.state.stage) return;
		const target = this.clampPaneIndex(paneIndex ?? this.state.focusedPane);
		this.setPaneTab(target, 'preview');
		this.state.focusedPane = target;
		this.state.stageOpen = true;
		this.persistPaneLayout();
	}

	setStageRatio(ratio: number | null): void {
		if (ratio === null) {
			this.state.stageRatio = null;
			if (typeof localStorage !== 'undefined') localStorage.removeItem(STAGE_RATIO_KEY);
			return;
		}
		const clamped = clampStageRatio(ratio);
		this.state.stageRatio = clamped;
		if (typeof localStorage !== 'undefined') {
			localStorage.setItem(STAGE_RATIO_KEY, String(clamped));
		}
	}

	setPaneRatio(ratio: number): void {
		const clamped = clampPaneRatio(ratio);
		this.state.paneRatio = clamped;
		if (typeof localStorage !== 'undefined') {
			localStorage.setItem(PANE_RATIO_KEY, String(clamped));
		}
	}

	paneContent(paneIndex: number): StageContent | null {
		const pane = this.state.panes[paneIndex];
		if (!pane?.activeTabId) return null;
		if (pane.activeTabId === 'preview') return this.state.stage;
		const artifact = this.state.artifacts.find((a) => a.id === pane.activeTabId);
		if (!artifact) return null;
		return artifactToStageContent(artifact);
	}

	paneArtifact(paneIndex: number): Artifact | undefined {
		const pane = this.state.panes[paneIndex];
		if (!pane?.activeTabId || pane.activeTabId === 'preview') return undefined;
		return this.state.artifacts.find((a) => a.id === pane.activeTabId);
	}

	get isSplit(): boolean {
		return this.state.panes.length === 2;
	}

	get effectiveStageFraction(): number {
		if (this.state.stageRatio !== null) return this.state.stageRatio;
		if (this.isSplit) return 0.7;
		for (let i = 0; i < this.state.panes.length; i++) {
			const content = this.paneContent(i);
			if (content) {
				const view = resolveStageView(content);
				if (view === 'terminal' || view === 'html') return 0.7;
			}
		}
		return 0.56;
	}

	private async openArtifactByRef(ref: ArtifactRef): Promise<void> {
		try {
			const { artifact } = await rest.getArtifact(ref.artifactId);
			this.upsertArtifact(artifact);
			this.openArtifact(artifact.id);
		} catch {
			this.upsertArtifact({
				id: ref.artifactId,
				kind: ref.kind as Artifact['kind'],
				title: ref.title,
				status: 'static',
				body: '',
				url: null,
				mime: null,
				sessionId: null,
				project: null,
				version: ref.version,
				pinned: false,
				createdAt: new Date().toISOString(),
				updatedAt: new Date().toISOString()
			});
			this.openArtifact(ref.artifactId);
		}
	}

	openArtifactShelf(): void {
		if (this.state.artifacts.length === 0) return;
		const focusedTab = this.state.panes[this.state.focusedPane]?.activeTabId;
		const target =
			(focusedTab && focusedTab !== 'preview'
				? this.state.artifacts.find((a) => a.id === focusedTab)
				: undefined) ?? this.state.artifacts[0];
		if (target) this.openArtifact(target.id);
	}

	get activeArtifact(): Artifact | undefined {
		return this.paneArtifact(this.state.focusedPane);
	}

	get displayStageContent(): StageContent | null {
		return this.paneContent(this.state.focusedPane);
	}

	get hasStageContent(): boolean {
		return this.state.panes.some((pane, index) => {
			if (!pane.activeTabId) return false;
			return this.paneContent(index) !== null;
		});
	}

	get hasUnseenArtifacts(): boolean {
		return this.state.unseenArtifactIds.size > 0;
	}

	private markArtifactSeen(id: string): void {
		if (!this.state.unseenArtifactIds.has(id)) return;
		const next = new Set(this.state.unseenArtifactIds);
		next.delete(id);
		this.state.unseenArtifactIds = next;
	}

	private markArtifactUnseen(id: string): void {
		if (this.state.unseenArtifactIds.has(id)) return;
		this.state.unseenArtifactIds = new Set([...this.state.unseenArtifactIds, id]);
	}

	private upsertArtifact(artifact: Artifact): void {
		const index = this.state.artifacts.findIndex((a) => a.id === artifact.id);
		if (index >= 0) {
			this.state.artifacts = [
				...this.state.artifacts.slice(0, index),
				artifact,
				...this.state.artifacts.slice(index + 1)
			];
		} else {
			this.state.artifacts = sortArtifacts([...this.state.artifacts, artifact]);
		}
		this.state.artifacts = sortArtifacts(this.state.artifacts);
	}

	private handleArtifactCreated(
		artifact: Artifact,
		messageId?: string,
		_turnId?: string
	): void {
		this.upsertArtifact(artifact);
		this.openArtifact(artifact.id);
		if (messageId) {
			this.upsertMessage({
				id: messageId,
				role: 'assistant',
				content: artifact.body || artifact.title,
				created_at: artifact.createdAt,
				artifactRef: {
					artifactId: artifact.id,
					version: artifact.version,
					kind: artifact.kind,
					title: artifact.title
				}
			});
		}
		if (artifact.kind === 'terminal' && artifact.sessionId) {
			this.ensureCodingSession(artifact.sessionId, artifact.project ?? artifact.title);
		}
	}

	private isArtifactVisible(artifactId: string): boolean {
		return (
			this.state.stageOpen &&
			this.state.panes.some((pane) => pane.activeTabId === artifactId)
		);
	}

	private handleArtifactUpdated(artifact: Artifact, author: 'agent' | 'user'): void {
		this.upsertArtifact(artifact);
		if (artifact.kind === 'terminal' && artifact.sessionId && artifact.status === 'live') {
			this.ensureCodingSession(artifact.sessionId, artifact.project ?? artifact.title);
			if (this.isArtifactVisible(artifact.id)) {
				this.attachCodingSession(artifact.sessionId);
			}
		}
		const isActiveVisible = this.isArtifactVisible(artifact.id);
		if (!isActiveVisible) {
			this.markArtifactUnseen(artifact.id);
		} else {
			this.markArtifactSeen(artifact.id);
		}
		if (author === 'user' && isActiveVisible) {
			// body refresh is automatic via reactive artifact list
		}
	}

	private handleArtifactStatus(
		artifactId: string,
		status: Artifact['status'],
		body: string | null
	): void {
		const index = this.state.artifacts.findIndex((a) => a.id === artifactId);
		if (index < 0) return;
		const existing = this.state.artifacts[index]!;
		const updated: Artifact = {
			...existing,
			status,
			...(body != null ? { body } : {})
		};
		this.state.artifacts = [
			...this.state.artifacts.slice(0, index),
			updated,
			...this.state.artifacts.slice(index + 1)
		];
		if (this.isArtifactVisible(artifactId)) {
			this.markArtifactSeen(artifactId);
		} else {
			this.markArtifactUnseen(artifactId);
		}
	}

	private handleArtifactDeleted(artifactId: string): void {
		this.state.artifacts = this.state.artifacts.filter((a) => a.id !== artifactId);
		this.markArtifactSeen(artifactId);
		const firstArtifact = this.state.artifacts[0];
		const fallback: string | null =
			firstArtifact?.id ?? (this.state.stage ? 'preview' : null);
		let panes = this.state.panes.map((pane) => ({
			activeTabId: pane.activeTabId === artifactId ? fallback : pane.activeTabId
		}));
		if (panes.length === 2 && panes[1]!.activeTabId === null) {
			panes = [panes[0]!];
			this.state.focusedPane = 0;
		}
		this.state.panes = panes;
		const hasContent = panes.some(
			(pane, index) => pane.activeTabId !== null && this.paneContent(index) !== null
		);
		if (!hasContent) {
			this.closeStage();
		} else {
			this.persistPaneLayout();
		}
	}

	saveArtifactEdit(artifactId: string, body: string): void {
		this.ws?.send({ type: 'artifact.edit', artifact_id: artifactId, body });
	}

	renameArtifact(artifactId: string, title: string): void {
		const trimmed = title.trim();
		if (!trimmed) return;
		this.ws?.send({ type: 'artifact.rename', artifact_id: artifactId, title: trimmed });
	}

	deleteArtifact(artifactId: string): void {
		this.ws?.send({ type: 'artifact.delete', artifact_id: artifactId });
	}

	pinArtifact(artifactId: string, pinned: boolean): void {
		this.ws?.send({ type: 'artifact.pin', artifact_id: artifactId, pinned });
	}

	closeStage(): void {
		this.state.stageOpen = false;
		clearStageState();
	}

	private restoreStageFromStorage(threadId: string): void {
		if (typeof sessionStorage === 'undefined') return;
		const raw = sessionStorage.getItem(STAGE_STORAGE_KEY);
		if (!raw) return;
		try {
			const saved = JSON.parse(raw) as {
				threadId: string;
				messageId?: string;
				panes?: (string | null)[];
				focusedPane?: number;
			};
			if (saved.threadId !== threadId) return;

			if (saved.messageId && !saved.panes) {
				const msg = this.state.messages.find((m) => m.id === saved.messageId);
				if (msg) this.openMessageInStage(msg);
				return;
			}

			if (!Array.isArray(saved.panes) || saved.panes.length === 0) return;

			const restored: StagePaneState[] = [];
			for (const entry of saved.panes.slice(0, 2)) {
				restored.push({ activeTabId: this.resolveSavedPaneTab(entry) });
			}
			if (restored.length === 0) return;

			const hasContent = restored.some(
				(pane, index) => pane.activeTabId !== null && this.paneContentForTab(pane.activeTabId) !== null
			);
			if (!hasContent) return;

			this.state.panes = restored.length === 2 ? restored : [restored[0]!];
			this.state.focusedPane = Math.min(
				saved.focusedPane ?? 0,
				this.state.panes.length - 1
			);
			this.state.stageOpen = true;
			for (let i = 0; i < this.state.panes.length; i++) {
				const artifact = this.paneArtifact(i);
				if (artifact) {
					this.markArtifactSeen(artifact.id);
					this.applyArtifactTerminalSideEffects(artifact);
				} else if (this.state.panes[i]?.activeTabId === 'preview' && this.state.stage) {
					this.applyTerminalSideEffects(this.state.stage);
				}
			}
		} catch {
			// ignore corrupt storage
		}
	}

	private paneContentForTab(tabId: string | null): StageContent | null {
		if (!tabId) return null;
		if (tabId === 'preview') return this.state.stage;
		const artifact = this.state.artifacts.find((a) => a.id === tabId);
		if (!artifact) return null;
		return artifactToStageContent(artifact);
	}

	openMessageInStage(message: ChatMessage): void {
		if (message.artifactRef) {
			const id = message.artifactRef.artifactId;
			if (this.state.artifacts.some((a) => a.id === id)) {
				this.openArtifact(id);
			} else {
				void this.openArtifactByRef(message.artifactRef);
			}
			return;
		}
		if (message.stage) {
			this.openStage({
				id: message.id,
				kind: message.stage.kind,
				title: message.stage.title,
				body: message.stage.body,
				url: message.stage.url,
				mime: message.stage.mime,
				sessionId: message.stage.sessionId,
				project: message.stage.project,
				source: 'artifact'
			});
			return;
		}
		const attachments = message.attachments ?? [];
		if (!message.content.trim() && attachments.length === 1) {
			this.openStage(stageContentFromAttachment(attachments[0]!));
			return;
		}
		this.openStage({
			id: message.id,
			body: message.content,
			source: 'message',
			title: deriveArtifactTitle(message.content)
		});
	}

	openAttachmentInStage(attachment: Attachment): void {
		this.openStage(stageContentFromAttachment(attachment));
	}

	editMessage(messageId: string, text: string): void {
		const trimmed = text.trim();
		if (!trimmed) return;

		const threadId = this.state.activeThreadId;
		if (!threadId || this.state.turnPhase !== 'idle') return;

		const index = this.state.messages.findIndex((m) => m.id === messageId);
		if (index < 0) return;

		const optimisticId = crypto.randomUUID();
		this.pendingEditUserId = optimisticId;
		this.editTurnActive = true;
		const userMsg: ChatMessage = {
			id: optimisticId,
			role: 'user',
			content: trimmed,
			created_at: new Date().toISOString()
		};
		this.state.messages = [...this.state.messages.slice(0, index), userMsg];

		const turnId = crypto.randomUUID();
		this.state.activeTurnId = turnId;
		this.state.turnPhase = 'thinking';

		const frame = {
			type: 'message' as const,
			thread_id: threadId,
			text: trimmed,
			turn_id: turnId,
			edit_of: messageId
		};

		if (this.state.offline || !this.ws?.send(frame)) {
			this.state.turnPhase = 'idle';
			this.state.activeTurnId = null;
			this.pendingEditUserId = null;
			this.editTurnActive = false;
			this.showToast('Cannot edit while offline');
			void this.reloadActiveMessages();
		}
	}

	private async reloadActiveMessages(): Promise<void> {
		const threadId = this.state.activeThreadId;
		if (!threadId) return;
		try {
			this.state.messages = await rest.getMessages(threadId);
			this.state.messages = dedupeMessages(this.state.messages);
		} catch {
			// keep current messages on failure
		}
	}

	async switchBranch(messageId: string): Promise<void> {
		const threadId = this.state.activeThreadId;
		if (!threadId || this.state.turnPhase !== 'idle') return;

		this.state.loadingMessages = true;
		try {
			this.state.messages = await rest.switchBranch(threadId, messageId);
			this.state.messages = dedupeMessages(this.state.messages);
			this.state.stage = null;
			this.state.panes = [{ activeTabId: null }];
			this.state.focusedPane = 0;
			this.state.stageOpen = false;
		} catch {
			this.showToast('Could not switch branch');
		} finally {
			this.state.loadingMessages = false;
		}
	}

	async sendMessage(text: string, attachmentPaths: string[] = []): Promise<void> {
		const trimmed = text.trim();
		if (!trimmed && attachmentPaths.length === 0) return;

		const threadId = this.state.activeThreadId;
		if (!threadId) return;

		if (this.state.turnPhase !== 'idle') {
			this.state.outboundQueue = [
				...this.state.outboundQueue,
				{
					id: crypto.randomUUID(),
					text: trimmed,
					attachments: attachmentPaths.length ? attachmentPaths : undefined,
					threadId
				}
			];
			return;
		}

		this.startTurn(trimmed, attachmentPaths, threadId);
	}

	editQueuedMessage(id: string): { text: string; attachments?: string[] } | null {
		const item = this.state.outboundQueue.find((q) => q.id === id);
		if (!item) return null;
		this.state.outboundQueue = this.state.outboundQueue.filter((q) => q.id !== id);
		return { text: item.text, attachments: item.attachments };
	}

	removeFromQueue(id: string): boolean {
		const before = this.state.outboundQueue.length;
		this.state.outboundQueue = this.state.outboundQueue.filter((q) => q.id !== id);
		return this.state.outboundQueue.length < before;
	}

	private startTurn(text: string, attachmentPaths: string[], threadId: string): boolean {
		const turnId = crypto.randomUUID();
		this.state.activeTurnId = turnId;
		this.state.turnPhase = 'thinking';

		const userMsg: ChatMessage = {
			id: crypto.randomUUID(),
			role: 'user',
			content: text,
			created_at: new Date().toISOString()
		};
		this.state.messages = [...this.state.messages, userMsg];

		const frame = {
			type: 'message' as const,
			thread_id: threadId,
			text,
			turn_id: turnId,
			attachments: attachmentPaths.length ? attachmentPaths : undefined
		};

		if (this.state.offline || !this.ws?.send(frame)) {
			const messageId = userMsg.id;
			this.state.messages = this.state.messages.map((m) =>
				m.id === messageId ? { ...m, status: 'offline-queued' as const } : m
			);
			void enqueueMessage({
				thread_id: threadId,
				text,
				attachments: attachmentPaths.length ? attachmentPaths : undefined
			}).then(() => this.refreshQueuedOfflineCount());
			this.state.turnPhase = 'idle';
			this.state.activeTurnId = null;
			return false;
		}
		return true;
	}

	cancelTurn(): void {
		if (this.state.turnPhase === 'idle') return;

		const turnId = this.state.activeTurnId;
		if (turnId) {
			const sent = this.ws?.send({ type: 'turn.cancel', turn_id: turnId });
			if (!sent) this.showToast('Could not send stop request');
		}

		this.commitPartialStream();
		this.state.turnPhase = 'idle';
		this.state.activeTurnId = null;
		this.flushOutboundQueue();
	}

	private upsertMessage(msg: ChatMessage): void {
		const index = this.state.messages.findIndex((m) => m.id === msg.id);
		if (index >= 0) {
			const existing = this.state.messages[index]!;
			this.state.messages = [
				...this.state.messages.slice(0, index),
				{ ...existing, ...msg },
				...this.state.messages.slice(index + 1)
			];
			return;
		}
		this.state.messages = [...this.state.messages, msg];
	}

	private commitPartialStream(): void {
		const content = this.state.streamingText;
		if (content) {
			const msg: ChatMessage = {
				id: crypto.randomUUID(),
				role: 'assistant',
				content,
				created_at: new Date().toISOString()
			};
			this.upsertMessage(msg);
		}
		this.state.streamingText = '';
		this.state.statusText = '';
	}

	private flushOutboundQueue(): void {
		if (this.state.turnPhase !== 'idle' || this.state.outboundQueue.length === 0) return;
		const [next, ...rest] = this.state.outboundQueue;
		if (!next) return;
		this.state.outboundQueue = rest;
		this.startTurn(next.text, next.attachments ?? [], next.threadId);
	}

	private finishTurn(messageId?: string, cancelled = false, llmDebug?: LlmDebug): void {
		const content = this.state.streamingText;
		const pendingFiles = this.state.attachments;
		if (content || pendingFiles.length > 0 || llmDebug) {
			const msg: ChatMessage = {
				id: messageId || crypto.randomUUID(),
				role: 'assistant',
				content: content || '',
				created_at: new Date().toISOString(),
				attachments: pendingFiles.length ? [...pendingFiles] : undefined,
				llmDebug
			};
			this.upsertMessage(msg);
			if (content && !cancelled && shouldAutoExpandToStage(content)) {
				// Agent-published artifacts opened via artifact.created; do not replace
				// them with an auto-expanded stream preview when the turn ends.
				const focusedPane = this.state.panes[this.state.focusedPane];
				const showingArtifact =
					!!focusedPane?.activeTabId && focusedPane.activeTabId !== 'preview';
				if (showingArtifact) {
					// keep artifact on stage
				} else {
					const current = this.state.stage;
					const stageView = current ? resolveStageView(current) : 'download';
					const keepStage =
						this.state.stageOpen &&
						focusedPane?.activeTabId === 'preview' &&
						current != null &&
						(stageView === 'html' || (!!current.url && stageView !== 'markdown'));
					if (!keepStage) {
						this.openStage({
							id: messageId || msg.id,
							body: content,
							source: 'stream',
							title: deriveArtifactTitle(content)
						});
					}
				}
			}
		}
		this.state.streamingText = '';
		this.state.statusText = '';
		this.state.attachments = [];
		this.state.turnPhase = 'idle';
		this.state.activeTurnId = null;
		if (this.editTurnActive && this.state.activeThreadId) {
			this.editTurnActive = false;
			void this.reloadActiveMessages();
		}
		this.flushOutboundQueue();
	}

	resolveApproval(approved: boolean): void {
		const approval = this.state.approvalQueue[0];
		if (!approval) return;
		this.ws?.send({ type: 'approval.resolve', id: approval.id, approved });
		void rest.resolveApproval(approval.id, approved).catch(() => {
			this.showToast('Could not resolve approval');
		});
		this.state.approvalQueue = this.state.approvalQueue.slice(1);
		this.state.pendingApprovals = Math.max(0, this.state.pendingApprovals - 1);
	}

	dismissApproval(): void {
		if (this.state.approvalQueue.length === 0) return;
		const [first, ...rest] = this.state.approvalQueue;
		if (!first) return;
		this.state.approvalQueue = [...rest, first];
	}

	private async sendQueued(msg: { thread_id: string; text: string; attachments?: string[] }): Promise<boolean> {
		if (this.state.turnPhase !== 'idle') return false;
		return this.startTurn(msg.text, msg.attachments ?? [], msg.thread_id);
	}

	private isStaleFrame(frame: ServerFrame): boolean {
		if ('thread_id' in frame && frame.thread_id && frame.thread_id !== this.state.activeThreadId) {
			return true;
		}
		if (
			'turn_id' in frame &&
			frame.turn_id &&
			this.state.activeTurnId &&
			frame.turn_id !== this.state.activeTurnId
		) {
			return true;
		}
		return false;
	}

	private ensureCodingSession(sessionId: string, project?: string): CodingSessionState {
		const existing = this.state.codingSessions[sessionId];
		if (existing) {
			if (project && !existing.project) {
				this.state.codingSessions = {
					...this.state.codingSessions,
					[sessionId]: { ...existing, project }
				};
				return this.state.codingSessions[sessionId]!;
			}
			return existing;
		}
		const created: CodingSessionState = {
			sessionId,
			project,
			output: [],
			exitCode: null
		};
		this.state.codingSessions = { ...this.state.codingSessions, [sessionId]: created };
		return created;
	}

	getCodingSession(sessionId: string): CodingSessionState | undefined {
		return this.state.codingSessions[sessionId];
	}

	attachCodingSession(sessionId: string): void {
		if (!sessionId) return;
		this.ws?.send({ type: 'coding.attach', session_id: sessionId });
	}

	sendCodingInput(sessionId: string, data: string): void {
		this.ws?.send({ type: 'coding.input', session_id: sessionId, data });
	}

	sendCodingResize(sessionId: string, cols: number, rows: number): void {
		this.ws?.send({ type: 'coding.resize', session_id: sessionId, cols, rows });
	}

	stopCodingSession(sessionId: string): void {
		this.ws?.send({ type: 'coding.stop', session_id: sessionId });
	}

	restartCodingSession(artifactId: string, prompt = ''): Promise<void> {
		return this.restartCodingSessionAsync(artifactId, prompt);
	}

	private async restartCodingSessionAsync(artifactId: string, prompt = ''): Promise<void> {
		try {
			const artifact = await rest.restartTerminalArtifact(artifactId, prompt);
			this.handleArtifactUpdated(artifact, 'user');
			if (artifact.sessionId) {
				this.ensureCodingSession(artifact.sessionId, artifact.project ?? artifact.title);
				this.attachCodingSession(artifact.sessionId);
			}
		} catch (error) {
			const message = error instanceof Error ? error.message : 'Could not restart session';
			this.showToast(message);
		}
	}

	private attachOpenTerminalStage(): void {
		if (!this.state.stageOpen) return;
		for (let i = 0; i < this.state.panes.length; i++) {
			const tab = this.state.panes[i]?.activeTabId;
			if (tab && tab !== 'preview') {
				const artifact = this.paneArtifact(i);
				if (artifact?.kind === 'terminal' && artifact.sessionId) {
					this.attachCodingSession(artifact.sessionId);
				}
			} else if (tab === 'preview') {
				const stage = this.state.stage;
				if (stage && resolveStageView(stage) === 'terminal') {
					const sessionId = terminalSessionId(stage);
					if (sessionId) this.attachCodingSession(sessionId);
				}
			}
		}
	}

	private appendCodingOutput(sessionId: string, data: string): void {
		const session = this.ensureCodingSession(sessionId);
		this.state.codingSessions = {
			...this.state.codingSessions,
			[sessionId]: { ...session, output: [...session.output, data] }
		};
	}

	private handleCodingFrame(frame: ServerFrame): void {
		switch (frame.type) {
			case 'coding.started': {
				this.state.codingSessions = {
					...this.state.codingSessions,
					[frame.session_id]: {
						sessionId: frame.session_id,
						project: frame.project,
						path: frame.path,
						output: [],
						exitCode: null
					}
				};
				const stage = this.state.stage;
				const anyPaneTerminal = this.state.panes.some((pane, index) => {
					if (!pane.activeTabId || pane.activeTabId === 'preview') return false;
					const artifact = this.paneArtifact(index);
					return (
						artifact?.kind === 'terminal' && artifact.sessionId === frame.session_id
					);
				});
				if (this.state.stageOpen && anyPaneTerminal) {
					// project title updates via artifact.updated
				} else if (
					this.state.stageOpen &&
					stage &&
					resolveStageView(stage) === 'terminal' &&
					terminalSessionId(stage) === frame.session_id &&
					this.state.panes.some((pane) => pane.activeTabId === 'preview')
				) {
					this.state.stage = {
						...stage,
						project: frame.project,
						title: frame.project
					};
				}
				break;
			}
			case 'coding.output':
				this.appendCodingOutput(frame.session_id, frame.data);
				break;
			case 'coding.exit': {
				const session = this.ensureCodingSession(frame.session_id);
				this.state.codingSessions = {
					...this.state.codingSessions,
					[frame.session_id]: { ...session, exitCode: frame.code }
				};
				break;
			}
		}
	}

	private handleFrame(frame: ServerFrame): void {
		if (frame.type.startsWith('coding.')) {
			this.handleCodingFrame(frame);
			return;
		}

		if (frame.type !== 'approval.request' && frame.type !== 'thread.switched' && frame.type !== 'thread.named' && frame.type !== 'error') {
			if (this.isStaleFrame(frame)) return;
		}

		switch (frame.type) {
			case 'turn.start':
				this.state.activeTurnId = frame.turn_id;
				this.state.turnPhase = 'thinking';
				break;
			case 'status':
				this.state.statusText = frame.text;
				if (this.state.turnPhase === 'thinking') this.state.turnPhase = 'streaming';
				break;
			case 'text.delta':
				this.state.streamingText = frame.text;
				this.state.turnPhase = 'streaming';
				break;
			case 'text.done':
				this.finishTurn(frame.message_id, false, frame.llm_debug);
				break;
			case 'user.saved':
				if (this.pendingEditUserId && frame.message_id) {
					this.state.messages = this.state.messages.map((m) =>
						m.id === this.pendingEditUserId ? { ...m, id: frame.message_id } : m
					);
					this.state.messages = dedupeMessages(this.state.messages);
					this.pendingEditUserId = null;
				}
				break;
			case 'turn.done':
				if (this.state.turnPhase !== 'idle') {
					this.finishTurn(frame.message_id, frame.cancelled);
				}
				break;
			case 'artifact': {
				const sessionId =
					frame.kind === 'terminal' ? frame.body.trim() : undefined;
				const stage = {
					kind: frame.kind,
					title: frame.title ?? frame.kind,
					body: frame.body,
					url: frame.url,
					mime: frame.mime,
					...(sessionId
						? { sessionId, project: frame.title ?? undefined }
						: {})
				};
				if (sessionId) {
					this.ensureCodingSession(sessionId, frame.title ?? undefined);
				}
				this.openStage({
					id: frame.id,
					...stage,
					source: 'artifact'
				});
				this.upsertMessage({
					id: frame.id,
					role: 'assistant',
					content: frame.body || frame.title || '',
					created_at: new Date().toISOString(),
					stage
				});
				break;
			}
			case 'artifact.created':
				this.handleArtifactCreated(
					mapArtifact(frame.artifact),
					frame.message_id,
					frame.turn_id
				);
				break;
			case 'artifact.updated':
				this.handleArtifactUpdated(mapArtifact(frame.artifact), frame.author);
				break;
			case 'artifact.status':
				this.handleArtifactStatus(frame.artifact_id, frame.status, frame.body);
				break;
			case 'artifact.deleted':
				this.handleArtifactDeleted(frame.artifact_id);
				break;
			case 'approval.request':
				this.state.approvalQueue = [
					...this.state.approvalQueue,
					{
						id: frame.id,
						description: frame.description,
						expires_at: frame.expires_at
					}
				];
				this.state.pendingApprovals += 1;
				break;
			case 'files':
				this.state.attachments = [...this.state.attachments, ...frame.items];
				break;
			case 'thread.suggest':
				this.state.threadSuggestReason = frame.reason;
				break;
			case 'thread.switched':
				if (frame.thread_id) {
					this.state.activeThreadId = frame.thread_id;
					this.state.threads = this.state.threads.map((t) => ({
						...t,
						is_active: t.id === frame.thread_id
					}));
				}
				break;
			case 'thread.named':
				if (frame.thread_id && frame.title) {
					this.state.threads = this.state.threads.map((t) =>
						t.id === frame.thread_id ? { ...t, title: frame.title } : t
					);
				}
				break;
			case 'reminder':
				this.state.statusText = `Reminder: ${frame.text}`;
				break;
			case 'error':
				this.showToast(frame.text);
				break;
		}
	}

	get activeThreadTitle(): string {
		const thread = this.state.threads.find((t) => t.id === this.state.activeThreadId);
		return thread?.title || 'Bark';
	}
}

export const app = new AppStore();
