const DISMISS_KEY = 'bark-install-dismissed';

export interface InstallPromptState {
	canInstall: boolean;
	isStandalone: boolean;
	dismissed: boolean;
}

export function getInstallState(): InstallPromptState {
	const isStandalone =
		typeof window !== 'undefined' &&
		(window.matchMedia('(display-mode: standalone)').matches ||
			(window.navigator as Navigator & { standalone?: boolean }).standalone === true);

	return {
		canInstall: false,
		isStandalone,
		dismissed: localStorage.getItem(DISMISS_KEY) === '1'
	};
}

export function dismissInstallBanner(): void {
	localStorage.setItem(DISMISS_KEY, '1');
}

export type BeforeInstallPromptEvent = Event & {
	prompt: () => Promise<void>;
	userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
};

export function bindInstallPrompt(onPrompt: (event: BeforeInstallPromptEvent) => void): () => void {
	if (typeof window === 'undefined') return () => {};

	const handler = (e: Event) => {
		e.preventDefault();
		onPrompt(e as BeforeInstallPromptEvent);
	};

	window.addEventListener('beforeinstallprompt', handler);
	return () => window.removeEventListener('beforeinstallprompt', handler);
}

export async function triggerInstall(event: BeforeInstallPromptEvent): Promise<boolean> {
	await event.prompt();
	const choice = await event.userChoice;
	return choice.outcome === 'accepted';
}
