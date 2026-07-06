<script lang="ts">
	import type { ApprovalRequest } from '$lib/types';
	import M3Icon from './M3Icon.svelte';

	let {
		approval,
		queueRemaining = 0,
		onApprove,
		onDeny,
		onDecideLater
	}: {
		approval: ApprovalRequest;
		queueRemaining?: number;
		onApprove: () => void;
		onDeny: () => void;
		onDecideLater?: () => void;
	} = $props();

	let resolving = $state(false);

	async function handleApprove() {
		if (resolving) return;
		resolving = true;
		await new Promise((r) => setTimeout(r, 100));
		onApprove();
		resolving = false;
	}

	async function handleDeny() {
		if (resolving) return;
		resolving = true;
		await new Promise((r) => setTimeout(r, 100));
		onDeny();
		resolving = false;
	}

	function handleKeydown(e: KeyboardEvent) {
		if (e.key === 'Escape') onDecideLater?.();
	}
</script>

<svelte:window onkeydown={handleKeydown} />

<div class="m3-dialog-scrim safe-top safe-bottom">
	<div
		class="m3-dialog"
		role="dialog"
		aria-modal="true"
		aria-labelledby="approval-title"
		tabindex="-1"
	>
		<div class="m3-dialog__content">
			<div class="flex items-start gap-3 mb-4">
				<M3Icon name="warning" size={28} />
				<div>
					<h2 id="approval-title" class="m3-title-large m-0">Approval needed</h2>
					<p class="m3-body-medium mt-2 mb-0">{approval.description}</p>
					{#if approval.expires_at}
						<p class="m3-body-small mt-2 mb-0">
							Expires {new Date(approval.expires_at).toLocaleTimeString()}
						</p>
					{/if}
					{#if queueRemaining > 0}
						<p class="m3-body-small mt-2 mb-0">{queueRemaining} more pending</p>
					{/if}
				</div>
			</div>
		</div>
		<div class="m3-dialog__actions">
			{#if onDecideLater}
				<button type="button" class="m3-text-button" disabled={resolving} onclick={onDecideLater}>
					Decide later
				</button>
			{/if}
			<button type="button" class="m3-text-button" disabled={resolving} onclick={handleDeny}>Deny</button>
			<button type="button" class="m3-filled-button" disabled={resolving} onclick={handleApprove}>
				Approve
			</button>
		</div>
	</div>
</div>
