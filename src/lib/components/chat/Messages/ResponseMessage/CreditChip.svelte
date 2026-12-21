<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import { getMessageCreditLogs } from '$lib/apis/credit';
	import { formatCredit, type CreditLog } from '$lib/utils/credit';
	import UsageBreakdown from './UsageBreakdown.svelte';

	const i18n = getContext('i18n');

	export let messageId: string;
	// Credits recorded on the message for its model calls.
	export let cost: number;
	export let usage: Record<string, unknown> | undefined = undefined;
	export let output: unknown[] | undefined = undefined;
	export let className = '';

	let show = false;
	let charges: CreditLog[] | null = null;
	let balance: string | null = null;
	let loading = false;
	let failed = false;

	const load = async () => {
		loading = true;
		failed = false;
		try {
			const res = await getMessageCreditLogs(getAccessToken(), messageId);
			charges = res?.logs ?? [];
			balance = res?.balance ?? null;
		} catch {
			failed = charges === null;
		}
		loading = false;
	};

	// Itemized charges include feature fees the message's own usage leaves out.
	$: shownCost =
		charges && charges.length > 0
			? charges.reduce((sum, log) => sum - (Number(log.detail?.amount) || 0), 0)
			: cost;
</script>

<Dropdown
	bind:show
	align="start"
	side="bottom"
	sideOffset={6}
	visualViewportAware
	maxHeight="min(28rem, calc(100dvh - 6rem))"
	contentClass="w-[min(18rem,calc(100vw-2rem))] overflow-y-auto overscroll-contain scrollbar-hidden rounded-xl border border-base-100 bg-base-0 p-3 shadow-lg dark:border-base-800 dark:bg-base-850"
	onOpenChange={(state) => {
		// The balance moves with every message, so refetch on each open.
		if (state) load();
	}}
>
	<button
		type="button"
		aria-label={$i18n.t('Credit usage details')}
		class="{className} inline-flex h-7 shrink-0 items-center gap-1 rounded-lg px-1.5 text-xs tabular-nums transition {show
			? 'bg-base-1000/5 text-base-700 dark:bg-base-0/5 dark:text-base-200'
			: 'text-base-500 hover:bg-base-1000/5 hover:text-base-700 dark:text-base-400 dark:hover:bg-base-0/5 dark:hover:text-base-200'}"
	>
		<span class="font-medium">{formatCredit(shownCost)}</span>
		<span>{$i18n.t('Credit')}</span>
	</button>

	<div slot="content">
		<UsageBreakdown {usage} {output} billing {charges} {balance} {loading} {failed} />
	</div>
</Dropdown>
