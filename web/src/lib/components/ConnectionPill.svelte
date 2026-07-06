<script lang="ts">
	let { label }: { label: string | null } = $props();

	const isReconnecting = $derived(label?.startsWith('Reconnecting'));
	const isOffline = $derived(label?.startsWith('Offline') || label === 'Disconnected');
</script>

{#if label}
	<span class="m3-chip" aria-live="polite">
		<span
			class="m3-status-dot {isReconnecting
				? 'm3-status-dot--reconnecting'
				: isOffline
					? 'm3-status-dot--offline'
					: 'm3-status-dot--connected'}"
		></span>
		{label}
	</span>
{/if}
