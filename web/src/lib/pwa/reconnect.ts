export interface ReconnectController {
	scheduleReconnect: (fn: () => void) => void;
	reset: () => void;
	bindVisibilityReconnect: (fn: () => void) => void;
}

const MIN_DELAY_MS = 1000;
const MAX_DELAY_MS = 30000;

export function createReconnectController(): ReconnectController {
	let attempt = 0;
	let timer: ReturnType<typeof setTimeout> | null = null;
	let visibilityBound = false;

	function clearTimer() {
		if (timer) {
			clearTimeout(timer);
			timer = null;
		}
	}

	return {
		scheduleReconnect(fn) {
			clearTimer();
			const delay = Math.min(MIN_DELAY_MS * 2 ** attempt, MAX_DELAY_MS);
			attempt += 1;
			timer = setTimeout(fn, delay);
		},
		reset() {
			attempt = 0;
			clearTimer();
		},
		bindVisibilityReconnect(fn) {
			if (visibilityBound || typeof document === 'undefined') return;
			visibilityBound = true;
			document.addEventListener('visibilitychange', () => {
				if (document.visibilityState === 'visible') {
					fn();
				}
			});
		}
	};
}
