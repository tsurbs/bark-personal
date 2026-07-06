<script lang="ts">
	import BrandMark from './BrandMark.svelte';
	import M3Icon from './M3Icon.svelte';
	import type { AuthState } from '$lib/types';

	let {
		authState,
		onSubmit,
		onRetry
	}: {
		authState: AuthState;
		onSubmit: (code: string) => Promise<boolean>;
		onRetry: () => void;
	} = $props();

	let code = $state('');
	let submitting = $state(false);
	let error = $state('');

	async function handleSubmit() {
		if (code.trim().length < 4) {
			error = 'Enter the pairing code from your Bark server';
			return;
		}
		submitting = true;
		error = '';
		try {
			const ok = await onSubmit(code.trim());
			if (!ok) error = 'Invalid pairing code. Try again.';
		} catch {
			error = 'Could not reach the server. Try again.';
		} finally {
			submitting = false;
		}
	}

	function handleKeydown(e: KeyboardEvent) {
		if (e.key === 'Enter') {
			e.preventDefault();
			void handleSubmit();
		}
	}
</script>

<div class="pairing-gate safe-top safe-bottom safe-x">
	<div class="pairing-gate__card">
		<BrandMark size="large" />
		<h1 class="m3-headline-small m-0 mt-4">Pair with Bark</h1>

		{#if authState === 'checking'}
			<p class="m3-body-medium mt-2 mb-0">Checking session…</p>
			<span class="m3-spinner mt-4" aria-label="Loading"></span>
		{:else if authState === 'error'}
			<p class="m3-body-medium mt-2 mb-4">Could not connect to Bark. Make sure the server is running on port 8080.</p>
			<button type="button" class="m3-filled-button" onclick={onRetry}>Retry</button>
		{:else}
			<p class="m3-body-medium mt-2 mb-4 m-0">
				Enter the 6-digit code from your Bark server to link this device.
			</p>
			<label class="pairing-gate__field">
				<span class="m3-label-medium">Pairing code</span>
				<input
					type="text"
					inputmode="numeric"
					autocomplete="one-time-code"
					maxlength="8"
					class="pairing-gate__input"
					placeholder="000000"
					bind:value={code}
					disabled={submitting}
					onkeydown={handleKeydown}
				/>
			</label>
			{#if error}
				<p class="pairing-gate__error m3-body-small m-0 mt-2" role="alert">{error}</p>
			{/if}
			<button
				type="button"
				class="m3-filled-button mt-4 w-full"
				disabled={submitting}
				aria-busy={submitting}
				onclick={handleSubmit}
			>
				{#if submitting}
					<span class="m3-spinner m3-spinner--on-primary" aria-hidden="true"></span>
				{:else}
					<M3Icon name="link" size={18} />
					<span class="ml-2">Pair device</span>
				{/if}
			</button>
		{/if}
	</div>
</div>
