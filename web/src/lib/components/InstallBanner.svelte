<script lang="ts">
	import { dismissInstallBanner, triggerInstall, type BeforeInstallPromptEvent } from '$lib/pwa/install';
	import M3Icon from './M3Icon.svelte';

	let {
		visible,
		onDismiss
	}: {
		visible: boolean;
		onDismiss: () => void;
	} = $props();

	let promptEvent = $state<BeforeInstallPromptEvent | null>(null);
	let installing = $state(false);

	const isIOS = $derived(
		typeof navigator !== 'undefined' &&
			(/iPad|iPhone|iPod/.test(navigator.userAgent) ||
				(navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1))
	);

	export function setPrompt(event: BeforeInstallPromptEvent) {
		promptEvent = event;
	}

	async function install() {
		if (!promptEvent || installing) return;
		installing = true;
		try {
			await triggerInstall(promptEvent);
		} finally {
			installing = false;
			promptEvent = null;
			onDismiss();
		}
	}

	function dismiss() {
		dismissInstallBanner();
		onDismiss();
	}
</script>

{#if visible}
	<div class="m3-banner safe-top safe-x" role="region" aria-label="Install app">
		<div class="flex items-center gap-3 min-w-0 flex-1">
			<M3Icon name="install_mobile" />
			{#if isIOS}
				<p class="m3-body-medium m-0">
					Install Bark: tap <strong>Share</strong> → <strong>Add to Home Screen</strong>
				</p>
			{:else}
				<p class="m3-body-medium m-0 truncate">Install Bark for notifications and full-screen use</p>
			{/if}
		</div>
		<div class="flex shrink-0 gap-1">
			{#if promptEvent && !isIOS}
				<button
					type="button"
					class="m3-filled-button"
					disabled={installing}
					aria-busy={installing}
					onclick={install}
				>
					{installing ? 'Installing…' : 'Install'}
				</button>
			{/if}
			<button type="button" class="m3-text-button" onclick={dismiss}>Dismiss</button>
		</div>
	</div>
{/if}
