<script lang="ts">
	import { app } from '$lib/stores/app.svelte';
	import ResizeHandle from './ResizeHandle.svelte';
	import StagePane from './StagePane.svelte';
	import StageTabBar from './StageTabBar.svelte';

	let { open, mobile }: { open: boolean; mobile: boolean } = $props();

	const paneRatio = $derived(app.state.paneRatio);
	const focusedPane = $derived(app.state.focusedPane);
</script>

{#if open}
	<div class="flex h-full min-h-0 w-full flex-1 flex-col">
	{#if mobile}
		<div class="m3-bottom-sheet safe-top safe-bottom flex min-h-0 flex-1 flex-col">
			<div class="m3-bottom-sheet__handle" aria-hidden="true"></div>
			<StageTabBar
				artifacts={app.state.artifacts}
				activeTabId={app.state.panes[focusedPane]?.activeTabId ?? null}
				previewActive={!!app.state.stage}
				previewTitle={app.state.stage?.title ?? 'Preview'}
				unseenArtifactIds={app.state.unseenArtifactIds}
				canSplit={false}
				onSelectTab={(id) => (id === 'preview' ? app.selectPreview(focusedPane) : app.openArtifact(id, focusedPane))}
				onSplit={() => app.splitPane()}
				onClosePane={() => app.closeStage()}
			/>
			{#if app.paneContent(focusedPane)}
				<div class="flex min-h-0 flex-1 flex-col overflow-hidden">
					<StagePane
					content={app.paneContent(focusedPane)}
					artifact={app.paneArtifact(focusedPane)}
					{mobile}
					focused={true}
					split={false}
					onFocus={() => app.focusPane(focusedPane)}
					onSaveEdit={(id, body) => app.saveArtifactEdit(id, body)}
					onRename={(id, title) => app.renameArtifact(id, title)}
					onDelete={(id) => app.deleteArtifact(id)}
					onPin={(id, pinned) => app.pinArtifact(id, pinned)}
				/>
				</div>
			{:else}
				<div class="bark-empty-state flex-1">
					<div class="bark-empty-state__inner">
						<p class="m3-body-medium m-0">Nothing open</p>
					</div>
				</div>
			{/if}
		</div>
	{:else}
		<div class="stage-area flex h-full min-h-0 flex-1">
			{#each app.state.panes as pane, i (i)}
				<div
					class="stage-pane"
					style={app.isSplit
						? `flex: ${i === 0 ? paneRatio : 1 - paneRatio} 1 0%`
						: 'flex: 1 1 0%'}
				>
					<StageTabBar
						artifacts={app.state.artifacts}
						activeTabId={pane.activeTabId}
						previewActive={!!app.state.stage}
						previewTitle={app.state.stage?.title ?? 'Preview'}
						unseenArtifactIds={app.state.unseenArtifactIds}
						canSplit={!app.isSplit}
						onSelectTab={(id) =>
							id === 'preview' ? app.selectPreview(i) : app.openArtifact(id, i)}
						onSplit={() => app.splitPane()}
						onClosePane={() => app.closePane(i)}
					/>
					{#if app.paneContent(i)}
						<StagePane
							content={app.paneContent(i)}
							artifact={app.paneArtifact(i)}
							{mobile}
							focused={app.state.focusedPane === i}
							split={app.isSplit}
							onFocus={() => app.focusPane(i)}
							onSaveEdit={(id, body) => app.saveArtifactEdit(id, body)}
							onRename={(id, title) => app.renameArtifact(id, title)}
							onDelete={(id) => app.deleteArtifact(id)}
							onPin={(id, pinned) => app.pinArtifact(id, pinned)}
						/>
					{:else}
						<div class="bark-empty-state flex-1">
							<div class="bark-empty-state__inner">
								<p class="m3-body-medium m-0">Nothing open</p>
							</div>
						</div>
					{/if}
				</div>
				{#if app.isSplit && i === 0}
					<ResizeHandle
						label="Resize panels"
						onRatio={(r) => app.setPaneRatio(r)}
						onReset={() => app.setPaneRatio(0.5)}
					/>
				{/if}
			{/each}
		</div>
	{/if}
	</div>
{/if}
