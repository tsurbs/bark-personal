<script lang="ts">
	import M3Icon from './M3Icon.svelte';

	let {
		label,
		queuedOfflineCount = 0
	}: {
		label: string | null;
		queuedOfflineCount?: number;
	} = $props();

	const show = $derived(!!label);
	const isOffline = $derived(label?.startsWith('Offline'));
</script>

{#if show}
	<div
		class="m3-banner {isOffline ? 'm3-banner--warning' : ''} safe-top safe-x"
		role="status"
	>
		<div class="flex items-center justify-center gap-2 w-full flex-wrap">
			<M3Icon name={isOffline ? 'cloud_off' : 'sync'} size={20} />
			<span class="m3-body-medium">{label}</span>
			{#if queuedOfflineCount > 0}
				<span class="m3-chip">{queuedOfflineCount} queued</span>
			{/if}
		</div>
	</div>
{/if}
