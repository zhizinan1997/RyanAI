<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { getModelFallbackConfig, setModelFallbackConfig } from '$lib/apis/configs';
	import Switch from '$lib/components/common/Switch.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import ModelSettingsLabel from '$lib/components/workspace/Models/ModelSettingsLabel.svelte';

	const i18n: any = getContext('i18n');

	export let dirty = false;
	export let models: Array<{
		id: string;
		name?: string;
		owned_by?: string;
		is_active?: boolean;
	}> = [];

	let loading = true;
	let loadFailed = false;
	let saving = false;
	let expanded = false;
	let savedSnapshot = '';

	let enabled = false;
	let fallbackModels: string[] = [];
	let maxAttempts = 2;
	let cooldownSeconds = 60;
	let failureThreshold = 3;
	let selectedAddModelId = '';

	$: modelById = new Map((models ?? []).map((model) => [model.id, model]));
	$: selectableModels = (models ?? []).filter(
		(model) =>
			Boolean(model?.id) &&
			model.is_active !== false &&
			model?.owned_by !== 'router' &&
			!model.id.startsWith('agent:') &&
			!fallbackModels.includes(model.id)
	);

	const clampInt = (value: unknown, fallback: number, min: number, max: number) => {
		if (value === '' || value === null || value === undefined) return fallback;
		const parsed = Number(value);
		if (!Number.isFinite(parsed)) return fallback;
		return Math.max(min, Math.min(max, Math.trunc(parsed)));
	};

	const getSnapshot = () =>
		JSON.stringify({
			enabled,
			fallbackModels,
			maxAttempts: clampInt(maxAttempts, 2, 1, 10),
			cooldownSeconds: clampInt(cooldownSeconds, 60, 0, 3600),
			failureThreshold: clampInt(failureThreshold, 3, 1, 20)
		});

	const updateDirty = async () => {
		await tick();
		dirty = savedSnapshot !== '' && getSnapshot() !== savedSnapshot;
	};

	const applyConfig = (res: any) => {
		enabled = Boolean(res?.ENABLE_MODEL_FALLBACK ?? false);
		fallbackModels = Array.isArray(res?.MODEL_FALLBACK_LIST) ? [...res.MODEL_FALLBACK_LIST] : [];
		maxAttempts = clampInt(res?.MODEL_FALLBACK_MAX_ATTEMPTS, 2, 1, 10);
		cooldownSeconds = clampInt(res?.MODEL_FALLBACK_COOLDOWN_SECONDS, 60, 0, 3600);
		failureThreshold = clampInt(res?.MODEL_FALLBACK_FAILURE_THRESHOLD, 3, 1, 20);
	};

	const moveModel = (idx: number, offset: number) => {
		const targetIdx = idx + offset;
		if (targetIdx < 0 || targetIdx >= fallbackModels.length) return;
		const next = [...fallbackModels];
		[next[idx], next[targetIdx]] = [next[targetIdx], next[idx]];
		fallbackModels = next;
		void updateDirty();
	};

	const removeModel = (idx: number) => {
		fallbackModels = fallbackModels.filter((_, itemIdx) => itemIdx !== idx);
		void updateDirty();
	};

	const addModel = () => {
		if (!selectableModels.some((model) => model.id === selectedAddModelId)) return;
		fallbackModels = [...fallbackModels, selectedAddModelId];
		selectedAddModelId = '';
		void updateDirty();
	};

	const init = async () => {
		loading = true;
		loadFailed = false;
		try {
			const res = await getModelFallbackConfig(getAccessToken());
			if (!res || !Array.isArray(res.MODEL_FALLBACK_LIST)) throw new Error();
			applyConfig(res);
			savedSnapshot = getSnapshot();
			dirty = false;
		} catch {
			savedSnapshot = '';
			loadFailed = true;
		} finally {
			loading = false;
		}
	};

	export const save = async () => {
		if (loading || loadFailed || saving || !savedSnapshot) return false;
		if (!dirty) {
			return true;
		}

		saving = true;
		const payload = {
			ENABLE_MODEL_FALLBACK: Boolean(enabled),
			MODEL_FALLBACK_LIST: fallbackModels,
			MODEL_FALLBACK_MAX_ATTEMPTS: clampInt(maxAttempts, 2, 1, 10),
			MODEL_FALLBACK_COOLDOWN_SECONDS: clampInt(cooldownSeconds, 60, 0, 3600),
			MODEL_FALLBACK_FAILURE_THRESHOLD: clampInt(failureThreshold, 3, 1, 20)
		};

		try {
			const res = await setModelFallbackConfig(getAccessToken(), payload);
			applyConfig(res);
			savedSnapshot = getSnapshot();
			dirty = false;
			toast.success($i18n.t('Model fallback configuration saved successfully'));
			return true;
		} catch (error: any) {
			toast.error(
				`${error?.detail ?? error ?? $i18n.t('Failed to save model fallback configuration')}`
			);
			return false;
		} finally {
			saving = false;
		}
	};

	onMount(async () => {
		await init();
	});
</script>

<div class="shrink-0 -mx-1">
	<button
		class="flex w-full items-center justify-between gap-2 rounded-md px-1 py-1.5 text-left text-xs font-normal text-base-600 focus-visible:outline focus-visible:outline-2 dark:text-base-400"
		type="button"
		aria-expanded={expanded}
		on:click={() => (expanded = !expanded)}
	>
		<ModelSettingsLabel
			label={$i18n.t('settings.admin.models.fallback.label')}
			description={$i18n.t('settings.admin.models.fallback.description')}
		/>
		<ChevronRight
			className={`size-3 text-base-400 transition-transform ${expanded ? 'rotate-90' : ''}`}
		/>
	</button>

	{#if expanded}
		{#if loading}
			<div class="py-1 pl-3 text-xs text-base-400 dark:text-base-600">{$i18n.t('Loading...')}</div>
		{:else if loadFailed}
			<div class="my-2 rounded-lg border border-amber-500/30 p-3 text-xs">
				<p role="status">{$i18n.t('settings.admin.models.fallback.loadError')}</p>
				<button type="button" class="mt-2 rounded px-2 py-1 font-medium underline" on:click={init}>
					{$i18n.t('settings.admin.models.fallback.retry')}
				</button>
			</div>
		{:else}
			<fieldset disabled={saving} aria-busy={saving} class="min-w-0 space-y-3 pb-2 pl-3 pr-1 pt-1">
				<div class="flex items-center justify-between gap-3">
					<div class="text-xs text-base-600 dark:text-base-400">
						<ModelSettingsLabel
							label={$i18n.t('settings.admin.models.fallback.enable.label')}
							description={$i18n.t('settings.admin.models.fallback.enable.description')}
						/>
					</div>
					<Switch
						bind:state={enabled}
						ariaLabel={$i18n.t('settings.admin.models.fallback.enable.label')}
						on:change={() => {
							void updateDirty();
						}}
					/>
				</div>

				<div class="space-y-1.5">
					<div class="text-xs text-base-600 dark:text-base-400">
						<ModelSettingsLabel
							label={$i18n.t('settings.admin.models.fallback.models.label')}
							description={$i18n.t('settings.admin.models.fallback.models.description')}
						/>
					</div>

					{#if fallbackModels.length === 0}
						<div class="py-1 text-xs text-base-400 dark:text-base-600">
							{$i18n.t('settings.admin.models.fallback.models.empty')}
						</div>
					{:else}
						<div class="space-y-1">
							{#each fallbackModels as modelId, idx (modelId)}
								{@const modelObj = modelById.get(modelId)}
								<div
									class="flex items-center justify-between gap-2 rounded-xl border border-base-100 px-2.5 py-1.5 text-xs dark:border-base-850"
								>
									<div class="flex min-w-0 flex-1 items-center gap-2">
										<span
											class="grid size-5 shrink-0 place-items-center rounded-full bg-base-100 font-mono text-[0.6875rem] text-base-600 dark:bg-base-850 dark:text-base-300"
										>
											{idx + 1}
										</span>
										<div class="min-w-0 flex-1">
											<div class="flex items-center gap-1.5">
												<span class="truncate font-medium text-base-800 dark:text-base-200">
													{modelObj?.name ?? modelId}
												</span>
												{#if !modelObj}
													<span
														class="shrink-0 rounded bg-amber-500/15 px-1.5 py-0.5 text-[0.625rem] text-amber-600 dark:text-amber-400"
													>
														{$i18n.t('Unavailable')}
													</span>
												{:else if modelObj?.is_active === false}
													<span
														class="shrink-0 rounded bg-base-500/15 px-1.5 py-0.5 text-[0.625rem] text-base-500 dark:text-base-400"
													>
														{$i18n.t('Disabled')}
													</span>
												{/if}
											</div>
											{#if modelObj?.name && modelObj.name !== modelId}
												<div class="truncate font-mono text-[0.6875rem] text-base-400">
													{modelId}
												</div>
											{/if}
										</div>
									</div>

									<div class="flex shrink-0 items-center gap-1">
										<button
											type="button"
											class="rounded p-0.5 text-base-400 transition hover:text-base-700 disabled:opacity-30 dark:hover:text-base-200"
											aria-label={$i18n.t('Move up')}
											disabled={idx === 0}
											on:click={() => moveModel(idx, -1)}
										>
											<ChevronUp className="size-3" strokeWidth="2" />
										</button>
										<button
											type="button"
											class="rounded p-0.5 text-base-400 transition hover:text-base-700 disabled:opacity-30 dark:hover:text-base-200"
											aria-label={$i18n.t('Move down')}
											disabled={idx === fallbackModels.length - 1}
											on:click={() => moveModel(idx, 1)}
										>
											<ChevronDown className="size-3" strokeWidth="2" />
										</button>
										<button
											type="button"
											class="rounded p-0.5 text-base-400 transition hover:text-base-700 dark:hover:text-base-200"
											aria-label={$i18n.t('Remove')}
											on:click={() => removeModel(idx)}
										>
											<XMark className="size-3" strokeWidth="2" />
										</button>
									</div>
								</div>
							{/each}
						</div>
					{/if}

					<div class="flex items-center gap-2 pt-0.5">
						<select
							class="h-8 min-w-0 flex-1 rounded-lg border border-base-100 bg-transparent px-2 text-xs outline-hidden dark:border-base-850 {selectedAddModelId
								? 'text-base-800 dark:text-base-200'
								: 'text-base-500'}"
							bind:value={selectedAddModelId}
							aria-label={$i18n.t('settings.admin.models.fallback.models.placeholder')}
						>
							<option value="" disabled>
								{$i18n.t('settings.admin.models.fallback.models.placeholder')}
							</option>
							{#each selectableModels as candidate (candidate.id)}
								<option value={candidate.id} class="bg-base-50 dark:bg-base-850">
									{candidate.name && candidate.name !== candidate.id
										? `${candidate.name} (${candidate.id})`
										: candidate.id}
								</option>
							{/each}
						</select>
						<button
							type="button"
							class="flex h-8 shrink-0 items-center gap-1 rounded-lg border border-base-100 px-2.5 text-xs text-base-700 transition hover:bg-base-1000/5 disabled:cursor-not-allowed disabled:opacity-40 dark:border-base-850 dark:text-base-200 dark:hover:bg-base-0/5"
							disabled={!selectedAddModelId}
							on:click={addModel}
						>
							<Plus className="size-3" strokeWidth="2" />
							{$i18n.t('settings.admin.models.fallback.models.add')}
						</button>
					</div>
				</div>

				<div class="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
					<div class="space-y-1">
						<div class="text-xs text-base-600 dark:text-base-400">
							<ModelSettingsLabel
								label={$i18n.t('settings.admin.models.fallback.maxAttempts.label')}
								description={$i18n.t('settings.admin.models.fallback.maxAttempts.description')}
							/>
						</div>
						<input
							type="number"
							min="1"
							max="10"
							class="h-8 w-full rounded-lg border border-base-100 bg-transparent px-2.5 text-xs text-base-800 outline-hidden dark:border-base-850 dark:text-base-200"
							bind:value={maxAttempts}
							aria-label={$i18n.t('settings.admin.models.fallback.maxAttempts.label')}
							on:input={() => {
								void updateDirty();
							}}
							on:change={() => {
								void updateDirty();
							}}
						/>
					</div>

					<div class="space-y-1">
						<div class="text-xs text-base-600 dark:text-base-400">
							<ModelSettingsLabel
								label={$i18n.t('settings.admin.models.fallback.cooldownSeconds.label')}
								description={$i18n.t('settings.admin.models.fallback.cooldownSeconds.description')}
							/>
						</div>
						<input
							type="number"
							min="0"
							max="3600"
							class="h-8 w-full rounded-lg border border-base-100 bg-transparent px-2.5 text-xs text-base-800 outline-hidden dark:border-base-850 dark:text-base-200"
							bind:value={cooldownSeconds}
							aria-label={$i18n.t('settings.admin.models.fallback.cooldownSeconds.label')}
							on:input={() => {
								void updateDirty();
							}}
							on:change={() => {
								void updateDirty();
							}}
						/>
					</div>

					<div class="space-y-1">
						<div class="text-xs text-base-600 dark:text-base-400">
							<ModelSettingsLabel
								label={$i18n.t('settings.admin.models.fallback.failureThreshold.label')}
								description={$i18n.t('settings.admin.models.fallback.failureThreshold.description')}
							/>
						</div>
						<input
							type="number"
							min="1"
							max="20"
							class="h-8 w-full rounded-lg border border-base-100 bg-transparent px-2.5 text-xs text-base-800 outline-hidden dark:border-base-850 dark:text-base-200"
							bind:value={failureThreshold}
							aria-label={$i18n.t('settings.admin.models.fallback.failureThreshold.label')}
							on:input={() => {
								void updateDirty();
							}}
							on:change={() => {
								void updateDirty();
							}}
						/>
					</div>
				</div>
			</fieldset>
		{/if}
	{/if}
</div>
