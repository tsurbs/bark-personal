<script lang="ts">
	import { onMount } from 'svelte';
	import ApprovalModal from '$lib/components/ApprovalModal.svelte';
	import ChatRail from '$lib/components/ChatRail.svelte';
	import ContentStage from '$lib/components/ContentStage.svelte';
	import ResizeHandle from '$lib/components/ResizeHandle.svelte';
	import InstallBanner from '$lib/components/InstallBanner.svelte';
	import M3Icon from '$lib/components/M3Icon.svelte';
	import OfflineBanner from '$lib/components/OfflineBanner.svelte';
	import PairingGate from '$lib/components/PairingGate.svelte';
	import ThreadSidebar from '$lib/components/ThreadSidebar.svelte';
	import { subscribeToPush } from '$lib/pwa/push';
	import { bindInstallPrompt, getInstallState } from '$lib/pwa/install';
	import { updateBadge } from '$lib/pwa/push';
	import { app } from '$lib/stores/app.svelte';

	let mobile = $state(false);
	let showInstall = $state(false);
	let sidebarOpen = $state(false);
	let installBanner: InstallBanner | undefined = $state();

	const currentApproval = $derived(app.state.approvalQueue[0] ?? null);
	const approvalQueueRemaining = $derived(Math.max(0, app.state.approvalQueue.length - 1));
	const paired = $derived(app.state.authState === 'paired');
	const showArtifactShelf = $derived(!app.state.stageOpen && app.state.artifacts.length > 0);
	const stageVisible = $derived(app.state.stageOpen && app.hasStageContent);

	onMount(() => {
		app.init();

		const params = new URLSearchParams(window.location.search);
		if (params.get('action') === 'new-thread') {
			void app.newThread();
			window.history.replaceState({}, '', '/');
		}
		if (params.get('action') === 'approvals') {
			window.history.replaceState({}, '', '/');
		}

		const mq = window.matchMedia('(max-width: 1023px)');
		const updateMobile = () => {
			mobile = mq.matches;
		};
		updateMobile();
		mq.addEventListener('change', updateMobile);

		const unbind = bindInstallPrompt((event) => {
			if (!getInstallState().isStandalone && !getInstallState().dismissed) {
				installBanner?.setPrompt(event);
				showInstall = true;
			}
		});

		void subscribeToPush().catch(() => {});

		return () => {
			mq.removeEventListener('change', updateMobile);
			unbind();
			app.destroy();
		};
	});

	$effect(() => {
		void updateBadge(app.state.pendingApprovals);
	});
</script>

<svelte:head>
	<title>{app.activeThreadTitle}</title>
</svelte:head>

{#if !paired}
	<PairingGate
		authState={app.state.authState}
		onSubmit={(code) => app.submitPairingCode(code)}
		onRetry={() => app.retryAuth()}
	/>
{:else}
	<div class="flex h-[100dvh] flex-col overflow-hidden m3-surface">
		<InstallBanner bind:this={installBanner} visible={showInstall} onDismiss={() => (showInstall = false)} />
		<OfflineBanner
			label={app.state.connectivityLabel}
			queuedOfflineCount={app.state.queuedOfflineCount}
		/>

		{#if app.state.toast}
			<div class="bark-toast safe-top safe-x" role="status" aria-live="polite">
				{app.state.toast.message}
			</div>
		{/if}

		<div class="flex min-h-0 flex-1">
			{#if !mobile}
				<ThreadSidebar
					threads={app.state.threads}
					activeThreadId={app.state.activeThreadId}
					creatingThread={app.state.creatingThread}
					optimisticThreadId={app.state.optimisticThreadId}
					onSelect={(id) => app.switchThread(id)}
					onNew={() => app.newThread()}
					onRename={(id, title) => app.renameThread(id, title)}
					onDelete={(id, keepContext) => app.deleteThread(id, keepContext)}
				/>
			{:else if sidebarOpen}
				<div class="fixed inset-0 z-30 flex">
					<button
						type="button"
						class="flex-1 border-0 cursor-pointer"
						style="background: rgba(0, 0, 0, 0.5)"
						aria-label="Close threads"
						onclick={() => (sidebarOpen = false)}
					></button>
					<div class="m3-surface-container-low flex" style="box-shadow: var(--md-sys-elevation-3)">
						<ThreadSidebar
							threads={app.state.threads}
							activeThreadId={app.state.activeThreadId}
							creatingThread={app.state.creatingThread}
							optimisticThreadId={app.state.optimisticThreadId}
							onSelect={(id) => {
								app.switchThread(id);
								sidebarOpen = false;
							}}
							onNew={() => {
								app.newThread();
								sidebarOpen = false;
							}}
							onRename={(id, title) => app.renameThread(id, title)}
							onDelete={(id, keepContext) => app.deleteThread(id, keepContext)}
						/>
					</div>
				</div>
			{/if}

			<div class="flex min-h-0 min-w-0 flex-1 relative">
				{#if mobile}
					<header class="mobile-chat-header safe-top safe-x">
						<button
							type="button"
							class="m3-tonal-button"
							aria-label="Show threads"
							onclick={() => (sidebarOpen = true)}
						>
							<M3Icon name="menu" size={20} />
						</button>
						<h1 class="m3-title-medium m-0 truncate mobile-chat-header__title">
							{app.activeThreadTitle}
						</h1>
						{#if showArtifactShelf}
							<button
								type="button"
								class="artifact-shelf-trigger artifact-shelf-trigger--compact"
								aria-label="{app.state.artifacts.length} thread artifacts"
								onclick={() => app.openArtifactShelf()}
							>
								<M3Icon name="layers" size={18} />
								<span class="artifact-shelf-trigger__count">{app.state.artifacts.length}</span>
								{#if app.hasUnseenArtifacts}
									<span class="artifact-shelf-trigger__dot" aria-hidden="true"></span>
								{/if}
							</button>
						{/if}
						{#if app.state.pendingApprovals > 0}
							<span class="m3-chip" aria-label="{app.state.pendingApprovals} pending approvals">
								{app.state.pendingApprovals}
							</span>
						{/if}
					</header>
				{/if}

				<ChatRail
					mobile={mobile}
					messages={app.state.messages}
					streamingText={app.state.streamingText}
					statusText={app.state.statusText}
					connectivityLabel={app.state.connectivityLabel}
					threadSuggestReason={app.state.threadSuggestReason}
					attachments={app.state.attachments}
					loadingMessages={app.state.loadingMessages}
					turnPhase={app.state.turnPhase}
					outboundQueue={app.state.outboundQueue}
					queuedOfflineCount={app.state.queuedOfflineCount}
					activeThreadId={app.state.activeThreadId}
					creatingThread={app.state.creatingThread}
					onSend={(text, paths) => app.sendMessage(text, paths)}
					onCancel={() => app.cancelTurn()}
					onNewThread={() => app.newThread()}
					onOpenStage={(msg) => app.openMessageInStage(msg)}
					onOpenAttachment={(attachment) => app.openAttachmentInStage(attachment)}
					onThreadSuggestStart={() => app.acceptThreadSuggest()}
					onThreadSuggestStay={() => app.dismissThreadSuggest()}
					onUploadError={(msg) => app.showToast(msg)}
					onEditQueued={(id) => app.editQueuedMessage(id)}
					onEditMessage={(id, text) => app.editMessage(id, text)}
					onSwitchBranch={(id) => app.switchBranch(id)}
					artifactCount={app.state.artifacts.length}
					stageOpen={app.state.stageOpen}
					hasUnseenArtifacts={app.hasUnseenArtifacts}
					onOpenArtifactShelf={() => app.openArtifactShelf()}
				/>

				{#if !mobile && stageVisible}
					<ResizeHandle
						label="Resize chat and stage"
						onRatio={(r) => app.setStageRatio(1 - r)}
						onReset={() => app.setStageRatio(null)}
					/>
				{/if}
				{#if mobile}
					<ContentStage open={stageVisible} {mobile} />
				{:else if stageVisible}
					<div
						class="stage-area-wrap"
						style={`flex: 0 0 ${app.effectiveStageFraction * 100}%`}
					>
						<ContentStage open={stageVisible} {mobile} />
					</div>
				{/if}
			</div>
		</div>
	</div>

	{#if currentApproval}
		<ApprovalModal
			approval={currentApproval}
			queueRemaining={approvalQueueRemaining}
			onApprove={() => app.resolveApproval(true)}
			onDeny={() => app.resolveApproval(false)}
			onDecideLater={() => app.dismissApproval()}
		/>
	{/if}
{/if}
