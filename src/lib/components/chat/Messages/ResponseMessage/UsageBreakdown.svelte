<script lang="ts">
	import { getContext } from 'svelte';

	import Spinner from '$lib/components/common/Spinner.svelte';
	import { toolCallLabel } from '../builtinToolLabels';
	import {
		describeCharge,
		formatCredit,
		messageCreditCost,
		messageTokens,
		type CreditLog
	} from '$lib/utils/credit';

	const i18n = getContext('i18n');

	// The reply's usage as saved on the message, summed over all its model calls.
	export let usage: Record<string, unknown> | undefined = undefined;
	// The reply's output items; its tool calls are listed.
	export let output: unknown[] | undefined = undefined;
	// Cost, itemized charges and the balance, shown when billing is set to true. The cost is
	// left out otherwise: only the itemized charges include feature fees.
	export let billing = false;
	export let charges: CreditLog[] | null = null;
	export let balance: string | null = null;
	export let loading = false;
	export let failed = false;

	const t = (key: string, options?: Record<string, unknown>) => $i18n.t(key, options);
	const numberFormatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
	const formatNumber = (value: number | null) =>
		value === null ? '- -' : numberFormatter.format(value);

	$: tokens = messageTokens(usage);
	$: recordedCost = messageCreditCost(usage);
	$: lines = (charges ?? []).map((log) => describeCharge(log, t));
	// The itemized total also covers feature charges, which the message's own usage does not.
	$: cost = lines.length > 0 ? lines.reduce((sum, line) => sum + line.amount, 0) : recordedCost;

	$: tokenTotal = (tokens.input ?? 0) + (tokens.output ?? 0);
	$: inputShare = tokenTotal > 0 ? Math.round(((tokens.input ?? 0) / tokenTotal) * 100) : 0;
	$: tokenExtras = [
		{ label: t('Cache hits'), value: tokens.cached },
		{ label: t('Cache writes'), value: tokens.cacheWrite },
		{ label: t('Reasoning'), value: tokens.reasoning }
	].filter((extra) => (extra.value ?? 0) > 0);

	const toolSummary = (items: unknown[] | undefined) => {
		const counts = new Map<string, number>();
		for (const item of (items ?? []) as Array<Record<string, any>>) {
			if (item?.type !== 'function_call' || item.hidden) continue;
			const label =
				toolCallLabel(item, true, item.status === 'failed', t) || String(item.name ?? '');
			if (label) counts.set(label, (counts.get(label) ?? 0) + 1);
		}
		return [...counts].map(([label, count]) => ({ label, count }));
	};
	$: tools = toolSummary(output);
</script>

<div class="flex flex-col text-xs text-base-900 dark:text-base-100">
	{#if billing && cost !== null}
		<div class="flex items-end justify-between gap-3">
			<div class="min-w-0">
				<div class="text-[11px] text-base-500 dark:text-base-400">{$i18n.t('This reply')}</div>
				<div class="mt-0.5 flex items-baseline gap-1">
					<span
						class="text-[1.05rem] font-semibold leading-tight tracking-[-0.02em] tabular-nums text-base-950 dark:text-white"
					>
						{formatCredit(cost)}
					</span>
					<span class="text-[11px] text-base-500 dark:text-base-400">{$i18n.t('Credit')}</span>
				</div>
			</div>
			{#if balance !== null}
				<div class="shrink-0 text-right">
					<div class="text-[11px] text-base-500 dark:text-base-400">
						{$i18n.t('Remaining credits')}
					</div>
					<div class="mt-0.5 font-medium tabular-nums text-base-800 dark:text-base-200">
						{formatCredit(balance)}
					</div>
				</div>
			{/if}
		</div>
		<div class="my-2.5 border-t border-base-100 dark:border-base-800"></div>
	{/if}

	<div class="flex items-baseline justify-between gap-2">
		<span class="text-[11px] text-base-500 dark:text-base-400">{$i18n.t('Tokens')}</span>
		<span class="font-semibold tabular-nums text-base-950 dark:text-white">
			{formatNumber(tokens.total)}
		</span>
	</div>
	<div class="mt-2 flex h-1.5 w-full overflow-hidden rounded-full bg-base-100 dark:bg-base-800">
		{#if tokenTotal > 0}
			<div class="h-full bg-base-900 dark:bg-white" style="width: {inputShare}%"></div>
			<div class="h-full bg-base-400/70 dark:bg-base-500" style="width: {100 - inputShare}%"></div>
		{/if}
	</div>
	<div class="mt-2 flex items-center justify-between gap-3 text-[11px]">
		<div class="flex items-center gap-1.5 text-base-500 dark:text-base-400">
			<span class="size-1.5 rounded-full bg-base-900 dark:bg-white"></span>
			<span>{$i18n.t('Input tokens')}</span>
			<span class="font-medium tabular-nums text-base-800 dark:text-base-200">
				{formatNumber(tokens.input)}
			</span>
		</div>
		<div class="flex items-center gap-1.5 text-base-500 dark:text-base-400">
			<span class="size-1.5 rounded-full bg-base-400 dark:bg-base-500"></span>
			<span>{$i18n.t('Output tokens')}</span>
			<span class="font-medium tabular-nums text-base-800 dark:text-base-200">
				{formatNumber(tokens.output)}
			</span>
		</div>
	</div>
	{#if tokenExtras.length > 0}
		<div class="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-base-500 dark:text-base-400">
			{#each tokenExtras as extra}
				<span>
					{extra.label}
					<span class="font-medium tabular-nums text-base-800 dark:text-base-200">
						{formatNumber(extra.value)}
					</span>
				</span>
			{/each}
		</div>
	{/if}
	{#if tokens.estimated}
		<div class="mt-1.5 text-[11px] text-base-400 dark:text-base-500">
			{$i18n.t('Token counts are estimated; the model service returned none')}
		</div>
	{/if}

	{#if tools.length > 0}
		<div class="my-2.5 border-t border-base-100 dark:border-base-800"></div>
		<div class="text-[11px] text-base-500 dark:text-base-400">{$i18n.t('Tool calls')}</div>
		<div class="mt-1.5 flex flex-wrap gap-1">
			{#each tools as tool}
				<span
					class="inline-flex max-w-full items-center gap-1 rounded-md bg-base-50 px-1.5 py-0.5 text-[11px] text-base-700 dark:bg-base-800 dark:text-base-200"
				>
					<span class="truncate">{tool.label}</span>
					{#if tool.count > 1}
						<span class="tabular-nums text-base-400 dark:text-base-500">×{tool.count}</span>
					{/if}
				</span>
			{/each}
		</div>
	{/if}

	{#if billing}
		<div class="my-2.5 border-t border-base-100 dark:border-base-800"></div>
		<div class="text-[11px] text-base-500 dark:text-base-400">{$i18n.t('How it was charged')}</div>
		{#if loading && charges === null}
			<div class="flex justify-center py-3"><Spinner className="size-4" /></div>
		{:else if failed}
			<div class="mt-1.5 text-[11px] text-base-500 dark:text-base-400">
				{$i18n.t('Failed to load charges')}
			</div>
		{:else if lines.length === 0}
			<div class="mt-1.5 text-[11px] text-base-500 dark:text-base-400">
				{$i18n.t('No itemized charges for this reply')}
			</div>
		{:else}
			<div class="mt-1.5 flex flex-col gap-1.5">
				{#each lines as line}
					<div class="flex items-start justify-between gap-3">
						<div class="min-w-0">
							<div class="truncate text-base-800 dark:text-base-200">{line.label}</div>
							{#if line.notes.length > 0}
								<div class="text-[11px] text-base-500 dark:text-base-400">
									{line.notes.join(' · ')}
								</div>
							{/if}
						</div>
						<span class="shrink-0 tabular-nums text-base-800 dark:text-base-200">
							{formatCredit(line.amount)}
						</span>
					</div>
				{/each}
				{#if lines.length > 1}
					<div
						class="flex items-center justify-between gap-3 border-t border-dashed border-base-100 pt-1.5 dark:border-base-800"
					>
						<span class="text-base-500 dark:text-base-400">{$i18n.t('Total')}</span>
						<span class="font-semibold tabular-nums text-base-950 dark:text-white">
							{formatCredit(cost)}
						</span>
					</div>
				{/if}
			</div>
		{/if}
	{/if}
</div>
