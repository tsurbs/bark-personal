import type { ClientFrame, ConnectionState, ServerFrame } from '$lib/types';
import { createReconnectController } from '$lib/pwa/reconnect';

export type WsEventHandler = (frame: ServerFrame) => void;
export type ConnectionHandler = (state: ConnectionState) => void;

export interface BarkWebSocketOptions {
	url?: string;
	token?: string | null;
	onFrame: WsEventHandler;
	onConnectionChange?: ConnectionHandler;
}

export class BarkWebSocket {
	private ws: WebSocket | null = null;
	private readonly baseUrl: string;
	private readonly token: string | null;
	private readonly onFrame: WsEventHandler;
	private readonly onConnectionChange?: ConnectionHandler;
	private readonly reconnect = createReconnectController();
	private intentionalClose = false;

	constructor(options: BarkWebSocketOptions) {
		const protocol = typeof window !== 'undefined' && window.location.protocol === 'https:' ? 'wss:' : 'ws:';
		this.baseUrl = options.url ?? `${protocol}//${window.location.host}/ws`;
		this.token = options.token ?? null;
		this.onFrame = options.onFrame;
		this.onConnectionChange = options.onConnectionChange;
	}

	private wsUrl(): string {
		if (!this.token) return this.baseUrl;
		const sep = this.baseUrl.includes('?') ? '&' : '?';
		return `${this.baseUrl}${sep}token=${encodeURIComponent(this.token)}`;
	}

	connect(): void {
		if (typeof window === 'undefined') return;
		this.intentionalClose = false;
		this.open();
		this.reconnect.bindVisibilityReconnect(() => this.open());
	}

	disconnect(): void {
		this.intentionalClose = true;
		this.reconnect.reset();
		if (this.ws) {
			this.ws.onclose = null;
			this.ws.close();
		}
		this.ws = null;
		this.onConnectionChange?.('offline');
	}

	send(frame: ClientFrame): boolean {
		if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return false;
		this.ws.send(JSON.stringify(frame));
		return true;
	}

	get connectionState(): ConnectionState {
		if (!this.ws) return 'offline';
		if (this.ws.readyState === WebSocket.OPEN) return 'connected';
		if (this.ws.readyState === WebSocket.CONNECTING) return 'reconnecting';
		return 'offline';
	}

	private open(): void {
		if (this.intentionalClose) return;
		const existing = this.ws;
		if (
			existing &&
			(existing.readyState === WebSocket.OPEN || existing.readyState === WebSocket.CONNECTING)
		) {
			return;
		}

		if (this.ws) {
			this.ws.onclose = null;
			this.ws.close();
			this.ws = null;
		}

		this.onConnectionChange?.('reconnecting');
		const ws = new WebSocket(this.wsUrl());
		this.ws = ws;

		ws.onopen = () => {
			this.reconnect.reset();
			this.onConnectionChange?.('connected');
		};

		ws.onmessage = (event) => {
			try {
				const frame = JSON.parse(String(event.data)) as ServerFrame;
				this.onFrame(frame);
			} catch {
				// ignore malformed frames
			}
		};

		ws.onclose = () => {
			if (this.intentionalClose) {
				this.onConnectionChange?.('offline');
				return;
			}
			this.onConnectionChange?.('reconnecting');
			this.reconnect.scheduleReconnect(() => this.open());
		};

		ws.onerror = () => {
			ws.close();
		};
	}
}
