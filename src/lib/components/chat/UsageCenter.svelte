<script context="module" lang="ts">
	type UsagePeriodKey = 'day' | 'week' | 'month';
	type LeaderboardTab = 'users' | 'models';

	type UsagePeriod = {
		start_time: number;
		end_time: number;
		input_tokens: number;
		output_tokens: number;
		total_tokens: number;
		conversation_count: number;
		credit_used: number;
	};

	type UserLeaderboardEntry = {
		rank: number;
		display_name: string;
		conversation_count: number;
		total_tokens: number;
		is_current_user: boolean;
	};

	type UserLeaderboardPeriod = {
		top: UserLeaderboardEntry[];
		current_user: UserLeaderboardEntry | null;
	};

	type ModelLeaderboardEntry = {
		rank: number;
		model_name: string;
		logo_url: string;
		call_count: number;
	};

	type UsageSummary = {
		credit: number;
		periods: Record<UsagePeriodKey, UsagePeriod>;
		user_leaderboards?: Record<UsagePeriodKey, UserLeaderboardPeriod>;
		model_leaderboards?: Record<UsagePeriodKey, ModelLeaderboardEntry[]>;
	};

	type UsageSummaryLoadOptions = {
		force?: boolean;
		showSpinner?: boolean;
	};

	const USAGE_SUMMARY_CACHE_TTL = 60 * 1000;
	const USAGE_SUMMARY_PREFETCH_DELAY = 600;

	let cachedUsageSummary: UsageSummary | null = null;
	let cachedUsageSummaryAt = 0;
	let cachedUsageSummaryToken = '';
	let usageSummaryRequest: Promise<UsageSummary | null> | null = null;
	let usageSummaryRequestToken = '';
</script>

<script lang="ts">
	import { getContext, onDestroy, onMount } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import { toast } from 'svelte-sonner';

	import { user } from '$lib/stores';
	import { getSessionUser } from '$lib/apis/auths';
	import { getMyUsageSummary } from '$lib/apis/credit';
	import { checkin as submitCheckin, getCheckinConfig } from '$lib/apis/checkin';
	import { WEBUI_BASE_URL } from '$lib/constants';

	import Calendar from '$lib/components/icons/Calendar.svelte';
	import CheckCircle from '$lib/components/icons/CheckCircle.svelte';
	import Gauge from '$lib/components/icons/Gauge.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	const i18n: Writable<i18nType> = getContext('i18n');

	const periodOptions: Array<{ key: UsagePeriodKey; label: string }> = [
		{ key: 'day', label: 'Today' },
		{ key: 'week', label: 'This week' },
		{ key: 'month', label: 'This month' }
	];

	let show = false;
	let loading = false;
	let error = '';
	let summary: UsageSummary | null = null;
	let selectedPeriod: UsagePeriodKey = 'day';
	let leaderboardTab: LeaderboardTab = 'users';
	let checkinEnabled = false;
	let checkedInToday = true;
	let checkinLoading = false;
	let usagePrefetchTimeout: ReturnType<typeof setTimeout> | null = null;

	const numberFormatter = new Intl.NumberFormat(undefined, {
		maximumFractionDigits: 0
	});

	const creditFormatter = new Intl.NumberFormat(undefined, {
		maximumFractionDigits: 6
	});

	const hasFreshUsageSummary = (token: string) =>
		!!cachedUsageSummary &&
		cachedUsageSummaryToken === token &&
		Date.now() - cachedUsageSummaryAt < USAGE_SUMMARY_CACHE_TTL;

	const loadUsageSummary = async ({
		force = false,
		showSpinner = true
	}: UsageSummaryLoadOptions = {}) => {
		const token = localStorage.token;
		if (!token) {
			summary = null;
			return null;
		}

		if (!force && hasFreshUsageSummary(token)) {
			summary = cachedUsageSummary;
			error = '';
			return summary;
		}

		if (usageSummaryRequest && usageSummaryRequestToken === token) {
			if (showSpinner && !summary) {
				loading = true;
			}
			const res = await usageSummaryRequest;
			if (res) {
				summary = res;
				error = '';
			}
			loading = false;
			return res;
		}

		if (showSpinner) {
			loading = true;
		}
		if (!summary) {
			error = '';
		}

		const requestToken = token;
		usageSummaryRequestToken = requestToken;
		const request = getMyUsageSummary(requestToken)
			.then((res) => {
				if (!res) {
					return null;
				}
				cachedUsageSummary = res;
				cachedUsageSummaryAt = Date.now();
				cachedUsageSummaryToken = requestToken;
				if (localStorage.token === requestToken) {
					summary = res;
					error = '';
				}
				return res;
			})
			.catch((err) => {
				console.error('Failed to load usage summary:', err);
				if (!summary && localStorage.token === requestToken) {
					error = `${err}`;
				}
				return null;
			})
			.finally(() => {
				if (usageSummaryRequest === request) {
					usageSummaryRequest = null;
					usageSummaryRequestToken = '';
				}
				loading = false;
			});

		usageSummaryRequest = request;
		return usageSummaryRequest;
	};

	const loadCheckinConfig = async () => {
		if (!localStorage.token) {
			checkinEnabled = false;
			checkedInToday = true;
			return;
		}

		const cfg = await getCheckinConfig(localStorage.token).catch(() => null);
		if (cfg) {
			checkinEnabled = !!cfg.checkin_enabled;
			checkedInToday = !!cfg.checked_in_today;
		} else {
			checkinEnabled = false;
			checkedInToday = true;
		}
	};

	const checkin = async () => {
		if (checkinLoading || checkedInToday) return;

		checkinLoading = true;
		const res = await submitCheckin(localStorage.token).catch((err) => {
			toast.error(`${err}`);
			return null;
		});
		checkinLoading = false;

		if (!res) {
			await loadCheckinConfig();
			return;
		}

		checkedInToday = true;
		toast.success($i18n.t('Check-in successful, +{{reward}} credit', { reward: res.reward ?? 0 }));
		await loadUsageSummary({ force: true });

		const sessionUser = await getSessionUser(localStorage.token).catch(() => null);
		if (sessionUser) {
			await user.set(sessionUser);
		}
	};

	const onVisibilityChange = () => {
		if (document.visibilityState === 'visible') {
			loadCheckinConfig();
		}
	};

	const formatNumber = (value?: number | null) => numberFormatter.format(value ?? 0);
	const formatCredit = (value?: number | null) => creditFormatter.format(value ?? 0);

	const rankBadgeClass = (rank: number) => {
		if (rank === 1) {
			return 'bg-amber-500/15 text-amber-700 ring-1 ring-inset ring-amber-500/25 dark:bg-amber-400/15 dark:text-amber-300 dark:ring-amber-400/25';
		}
		if (rank === 2) {
			return 'bg-slate-500/12 text-slate-600 ring-1 ring-inset ring-slate-500/20 dark:bg-slate-300/12 dark:text-slate-300 dark:ring-slate-300/20';
		}
		if (rank === 3) {
			return 'bg-orange-500/12 text-orange-700 ring-1 ring-inset ring-orange-500/20 dark:bg-orange-400/12 dark:text-orange-300 dark:ring-orange-400/20';
		}
		return 'text-base-400 dark:text-base-500';
	};

	const modelLogoSrc = (logoUrl?: string | null) =>
		logoUrl?.startsWith('/api/') || logoUrl?.startsWith('/static/')
			? `${WEBUI_BASE_URL}${logoUrl}`
			: logoUrl || '/favicon.png';

	const fallbackModelLogo = (event: Event) => {
		const img = event.currentTarget as HTMLImageElement | null;
		if (img) {
			img.src = '/favicon.png';
		}
	};

	$: currentPeriod = summary?.periods?.[selectedPeriod] ?? null;
	$: currentUserLeaderboard = summary?.user_leaderboards?.[selectedPeriod] ?? null;
	$: userLeaderboardTop = currentUserLeaderboard?.top ?? [];
	$: currentUserLeaderboardEntry = currentUserLeaderboard?.current_user ?? null;
	$: showCurrentUserLeaderboardEntry =
		!!currentUserLeaderboardEntry &&
		!userLeaderboardTop.some((entry) => entry.rank === currentUserLeaderboardEntry?.rank);
	$: modelLeaderboard = summary?.model_leaderboards?.[selectedPeriod] ?? [];
	$: maxModelCalls = Math.max(1, ...modelLeaderboard.map((entry) => entry.call_count ?? 0));
	$: tokenTotal = (currentPeriod?.input_tokens ?? 0) + (currentPeriod?.output_tokens ?? 0);
	$: inputShare =
		tokenTotal > 0 ? Math.round(((currentPeriod?.input_tokens ?? 0) / tokenTotal) * 100) : 0;
	$: outputShare = tokenTotal > 0 ? 100 - inputShare : 0;
	$: isEmpty =
		currentPeriod &&
		currentPeriod.total_tokens === 0 &&
		currentPeriod.conversation_count === 0 &&
		currentPeriod.credit_used === 0;
	$: showCheckinBadge = checkinEnabled && !checkedInToday;

	onMount(() => {
		loadCheckinConfig();
		usagePrefetchTimeout = setTimeout(() => {
			loadUsageSummary({ showSpinner: false });
		}, USAGE_SUMMARY_PREFETCH_DELAY);
		document.addEventListener('visibilitychange', onVisibilityChange);
	});

	onDestroy(() => {
		if (usagePrefetchTimeout) {
			clearTimeout(usagePrefetchTimeout);
		}
		document.removeEventListener('visibilitychange', onVisibilityChange);
	});
</script>

<Dropdown
	bind:show
	align="end"
	side="bottom"
	sideOffset={8}
	maxHeight="min(39rem, calc(100dvh - 5rem))"
	contentClass="w-[min(416px,calc(100vw-2rem))] overflow-y-auto overscroll-contain scrollbar-hidden rounded-2xl border border-black/[0.08] bg-white/[0.94] p-3 backdrop-blur-2xl shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_24px_64px_-18px_rgba(15,23,42,0.22),0_4px_16px_-6px_rgba(15,23,42,0.08)] dark:border-white/[0.1] dark:bg-[#141518]/[0.94] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.07),0_28px_72px_-16px_rgba(0,0,0,0.72)]"
	onOpenChange={(state) => {
		if (state) {
			loadUsageSummary({ showSpinner: !summary });
			loadCheckinConfig();
		}
	}}
>
	<Tooltip content={$i18n.t('Usage')}>
		<button
			class="relative flex size-9 cursor-pointer items-center justify-center rounded-xl transition-colors {show
				? 'bg-base-100/80 text-base-950 dark:bg-base-850 dark:text-white'
				: 'hover:bg-base-100/60 dark:hover:bg-base-850'}"
			aria-label={$i18n.t('Usage')}
			type="button"
		>
			<div class="m-auto self-center">
				<Gauge className="size-5" strokeWidth="1.45" />
			</div>
			{#if showCheckinBadge}
				<span class="pointer-events-none absolute right-1.5 top-1.5 flex size-2">
					<span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-rose-500/60"
					></span>
					<span
						class="relative inline-flex size-2 rounded-full bg-rose-500 ring-2 ring-white dark:ring-base-900"
					></span>
				</span>
			{/if}
		</button>
	</Tooltip>

	<div slot="content" class="flex flex-col gap-3">
		<!-- Balance Hero + Daily Check-in -->
		<div
			class="relative overflow-hidden rounded-xl border border-black/[0.06] bg-linear-to-b from-black/[0.02] to-black/[0.04] p-3.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] dark:border-white/[0.08] dark:from-white/[0.04] dark:to-white/[0.02] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]"
		>
			<div class="flex items-start justify-between gap-3">
				<div class="min-w-0">
					<div
						class="flex items-center gap-1.5 text-[11px] font-medium text-base-500 dark:text-base-400"
					>
						<span>{$i18n.t('Credit')}</span>
						{#if loading}
							<Spinner className="size-3 text-base-400" />
						{/if}
					</div>
					<div
						class="mt-1 truncate text-[1.6rem] font-semibold leading-none tracking-[-0.03em] tabular-nums text-base-950 dark:text-white"
					>
						{formatCredit(summary?.credit)}
					</div>
				</div>

				<span
					class="shrink-0 rounded-full border border-black/[0.06] bg-white/80 px-2.5 py-0.5 text-[11px] font-medium text-base-500 dark:border-white/[0.08] dark:bg-white/[0.05] dark:text-base-400"
				>
					{$i18n.t('Usage')}
				</span>
			</div>

			{#if checkinEnabled}
				<div
					class="mt-3 flex items-center justify-between gap-2.5 border-t border-black/[0.06] pt-2.5 dark:border-white/[0.07]"
				>
					<div class="min-w-0">
						<div class="text-xs font-medium text-base-900 dark:text-base-100">
							{$i18n.t('Daily Check-in')}
						</div>
						<div class="mt-0.5 truncate text-[11px] text-base-500 dark:text-base-400">
							{checkedInToday
								? $i18n.t('Checked in today')
								: $i18n.t('Get a weighted random credit reward')}
						</div>
					</div>
					<button
						type="button"
						class="shrink-0 inline-flex h-7 items-center gap-1.5 rounded-full px-3 text-xs font-medium transition-all active:scale-[0.98] disabled:cursor-not-allowed {checkedInToday
							? 'border border-black/[0.06] bg-black/[0.04] text-base-500 dark:border-white/[0.07] dark:bg-white/[0.05] dark:text-base-400'
							: 'bg-base-950 text-white shadow-[0_6px_18px_-8px_rgba(0,0,0,0.55)] hover:bg-base-800 dark:bg-white dark:text-base-950 dark:hover:bg-base-100'} disabled:opacity-65"
						disabled={checkinLoading || checkedInToday}
						on:click={checkin}
					>
						{#if checkinLoading}
							<Spinner className="size-3" />
						{:else if checkedInToday}
							<CheckCircle className="size-3.5" strokeWidth="1.8" />
						{:else}
							<Calendar className="size-3.5" strokeWidth="1.8" />
						{/if}
						{checkedInToday ? $i18n.t('Checked in today') : $i18n.t('Check in')}
					</button>
				</div>
			{/if}
		</div>

		<!-- Period Segmented Control -->
		<div
			class="grid grid-cols-3 gap-0.5 rounded-xl bg-black/[0.04] p-1 text-xs dark:bg-white/[0.05]"
		>
			{#each periodOptions as option}
				<button
					type="button"
					class="rounded-lg px-2 py-1.5 font-medium transition-all {selectedPeriod === option.key
						? 'bg-white text-base-950 shadow-[0_1px_3px_rgba(0,0,0,0.08)] dark:bg-white/[0.12] dark:text-white dark:shadow-none'
						: 'text-base-500 hover:text-base-900 dark:text-base-400 dark:hover:text-base-100'}"
					on:click={() => {
						selectedPeriod = option.key;
					}}
				>
					{$i18n.t(option.label)}
				</button>
			{/each}
		</div>

		{#if error}
			<div
				class="rounded-xl border border-red-500/20 bg-red-500/5 px-3 py-5 text-center text-xs text-red-600 dark:text-red-400"
			>
				{error}
			</div>
		{:else if loading && !summary}
			<div class="py-8">
				<Spinner className="mx-auto size-5 text-base-400" />
			</div>
		{:else if currentPeriod}
			{#if isEmpty}
				<div class="py-1 text-center text-[11px] text-base-400 dark:text-base-500">
					{$i18n.t('No usage yet')}
				</div>
			{/if}

			<!-- Bento Usage Metrics -->
			<div class="grid grid-cols-2 gap-2">
				<div
					class="rounded-xl border border-black/[0.06] bg-white/70 px-3 py-2.5 dark:border-white/[0.07] dark:bg-white/[0.025]"
				>
					<div class="text-[11px] text-base-500 dark:text-base-400">
						{$i18n.t('Credit used')}
					</div>
					<div
						class="mt-1 truncate text-[1.05rem] font-semibold leading-tight tracking-[-0.02em] tabular-nums text-base-950 dark:text-white"
					>
						{formatCredit(currentPeriod.credit_used)}
					</div>
				</div>

				<div
					class="rounded-xl border border-black/[0.06] bg-white/70 px-3 py-2.5 dark:border-white/[0.07] dark:bg-white/[0.025]"
				>
					<div class="text-[11px] text-base-500 dark:text-base-400">
						{$i18n.t('Conversations')}
					</div>
					<div
						class="mt-1 truncate text-[1.05rem] font-semibold leading-tight tracking-[-0.02em] tabular-nums text-base-950 dark:text-white"
					>
						{formatNumber(currentPeriod.conversation_count)}
					</div>
				</div>

				<div
					class="col-span-2 rounded-xl border border-black/[0.06] bg-white/70 px-3 py-2.5 dark:border-white/[0.07] dark:bg-white/[0.025]"
				>
					<div class="flex items-baseline justify-between gap-2">
						<span class="text-[11px] text-base-500 dark:text-base-400">{$i18n.t('Tokens')}</span>
						<span
							class="text-sm font-semibold tracking-[-0.02em] tabular-nums text-base-950 dark:text-white"
						>
							{formatNumber(currentPeriod.total_tokens)}
						</span>
					</div>

					<!-- Input / Output ratio bar -->
					<div
						class="mt-2 flex h-1.5 w-full overflow-hidden rounded-full bg-black/[0.06] dark:bg-white/[0.08]"
					>
						{#if tokenTotal > 0}
							<div
								class="h-full bg-base-900 transition-all duration-300 dark:bg-white"
								style="width: {inputShare}%"
							></div>
							<div
								class="h-full bg-base-400/70 transition-all duration-300 dark:bg-base-500"
								style="width: {outputShare}%"
							></div>
						{/if}
					</div>

					<div class="mt-2 flex items-center justify-between gap-3 text-[11px]">
						<div class="flex items-center gap-1.5 text-base-500 dark:text-base-400">
							<span class="size-1.5 rounded-full bg-base-900 dark:bg-white"></span>
							<span>{$i18n.t('Input tokens')}</span>
							<span class="font-medium tabular-nums text-base-800 dark:text-base-200">
								{formatNumber(currentPeriod.input_tokens)}
							</span>
						</div>
						<div class="flex items-center gap-1.5 text-base-500 dark:text-base-400">
							<span class="size-1.5 rounded-full bg-base-400 dark:bg-base-500"></span>
							<span>{$i18n.t('Output tokens')}</span>
							<span class="font-medium tabular-nums text-base-800 dark:text-base-200">
								{formatNumber(currentPeriod.output_tokens)}
							</span>
						</div>
					</div>
				</div>
			</div>

			<!-- Unified Tabbed Leaderboards -->
			<div
				class="overflow-hidden rounded-xl border border-black/[0.06] bg-white/70 dark:border-white/[0.07] dark:bg-white/[0.025]"
			>
				<div
					class="flex items-center justify-between gap-2 border-b border-black/[0.05] px-2.5 py-2 dark:border-white/[0.06]"
				>
					<div
						class="inline-flex items-center gap-0.5 rounded-lg bg-black/[0.04] p-0.5 dark:bg-white/[0.05]"
					>
						<button
							type="button"
							class="rounded-md px-2.5 py-1 text-[11px] font-medium transition-all {leaderboardTab ===
							'users'
								? 'bg-white text-base-950 shadow-2xs dark:bg-white/[0.12] dark:text-white'
								: 'text-base-500 hover:text-base-900 dark:text-base-400 dark:hover:text-base-100'}"
							on:click={() => {
								leaderboardTab = 'users';
							}}
						>
							{$i18n.t('User leaderboard')}
						</button>
						<button
							type="button"
							class="rounded-md px-2.5 py-1 text-[11px] font-medium transition-all {leaderboardTab ===
							'models'
								? 'bg-white text-base-950 shadow-2xs dark:bg-white/[0.12] dark:text-white'
								: 'text-base-500 hover:text-base-900 dark:text-base-400 dark:hover:text-base-100'}"
							on:click={() => {
								leaderboardTab = 'models';
							}}
						>
							{$i18n.t('Model calls')}
						</button>
					</div>

					<span class="text-[10px] font-medium text-base-400 dark:text-base-500">
						{$i18n.t('Top {{count}}', { count: leaderboardTab === 'users' ? 10 : 5 })}
					</span>
				</div>

				{#if leaderboardTab === 'users'}
					{#if userLeaderboardTop.length === 0}
						<div class="px-3 py-6 text-center text-[11px] text-base-400 dark:text-base-500">
							{$i18n.t('No leaderboard yet')}
						</div>
					{:else}
						<div class="p-2">
							<div
								class="grid grid-cols-[1.75rem_minmax(0,1fr)_3.75rem_4.75rem] gap-2 px-2 pb-1.5 text-[10px] font-medium text-base-400 dark:text-base-500"
							>
								<div>#</div>
								<div>{$i18n.t('User')}</div>
								<div class="truncate text-right">{$i18n.t('Conversations')}</div>
								<div class="text-right">{$i18n.t('Tokens')}</div>
							</div>

							<div class="flex flex-col gap-0.5">
								{#each userLeaderboardTop as entry (entry.rank)}
									<div
										class="grid grid-cols-[1.75rem_minmax(0,1fr)_3.75rem_4.75rem] items-center gap-2 rounded-lg px-2 py-1.5 text-xs transition-colors {entry.is_current_user
											? 'bg-black/[0.05] font-medium text-base-950 dark:bg-white/[0.08] dark:text-white'
											: 'text-base-700 hover:bg-black/[0.025] dark:text-base-300 dark:hover:bg-white/[0.03]'}"
									>
										<div>
											<span
												class="inline-flex size-5 items-center justify-center rounded-md text-[10px] font-semibold tabular-nums {rankBadgeClass(
													entry.rank
												)}"
											>
												{entry.rank}
											</span>
										</div>
										<div class="min-w-0 flex items-center gap-1.5">
											<span class="truncate">{entry.display_name}</span>
											{#if entry.is_current_user}
												<span
													class="shrink-0 rounded-full bg-base-950 px-1.5 py-0.5 text-[9px] font-medium leading-none text-white dark:bg-white dark:text-base-950"
												>
													{$i18n.t('Me')}
												</span>
											{/if}
										</div>
										<div class="text-right tabular-nums text-base-500 dark:text-base-400">
											{formatNumber(entry.conversation_count)}
										</div>
										<div class="text-right tabular-nums">{formatNumber(entry.total_tokens)}</div>
									</div>
								{/each}

								{#if showCurrentUserLeaderboardEntry && currentUserLeaderboardEntry}
									<div class="my-1 border-t border-black/[0.06] dark:border-white/[0.07]"></div>
									<div
										class="grid grid-cols-[1.75rem_minmax(0,1fr)_3.75rem_4.75rem] items-center gap-2 rounded-lg bg-black/[0.05] px-2 py-1.5 text-xs font-medium text-base-950 dark:bg-white/[0.08] dark:text-white"
									>
										<div class="pl-0.5 text-[10px] tabular-nums text-base-500 dark:text-base-400">
											#{currentUserLeaderboardEntry.rank}
										</div>
										<div class="min-w-0 flex items-center gap-1.5">
											<span class="truncate">{currentUserLeaderboardEntry.display_name}</span>
											<span
												class="shrink-0 rounded-full bg-base-950 px-1.5 py-0.5 text-[9px] font-medium leading-none text-white dark:bg-white dark:text-base-950"
											>
												{$i18n.t('Me')}
											</span>
										</div>
										<div class="text-right tabular-nums text-base-500 dark:text-base-400">
											{formatNumber(currentUserLeaderboardEntry.conversation_count)}
										</div>
										<div class="text-right tabular-nums">
											{formatNumber(currentUserLeaderboardEntry.total_tokens)}
										</div>
									</div>
								{/if}
							</div>
						</div>
					{/if}
				{:else if modelLeaderboard.length === 0}
					<div class="px-3 py-6 text-center text-[11px] text-base-400 dark:text-base-500">
						{$i18n.t('No model calls yet')}
					</div>
				{:else}
					<div class="p-2">
						<div
							class="grid grid-cols-[1.75rem_minmax(0,1fr)_4rem] gap-2 px-2 pb-1.5 text-[10px] font-medium text-base-400 dark:text-base-500"
						>
							<div>#</div>
							<div>{$i18n.t('Model')}</div>
							<div class="text-right">{$i18n.t('Calls')}</div>
						</div>

						<div class="flex flex-col gap-1">
							{#each modelLeaderboard as entry (entry.rank)}
								{@const barWidth = Math.max(
									6,
									Math.round(((entry.call_count ?? 0) / maxModelCalls) * 100)
								)}
								<div
									class="relative grid grid-cols-[1.75rem_minmax(0,1fr)_4rem] items-center gap-2 overflow-hidden rounded-lg px-2 py-1.5 text-xs text-base-700 dark:text-base-300"
								>
									<div
										class="pointer-events-none absolute inset-y-0 left-0 rounded-lg bg-black/[0.035] dark:bg-white/[0.045]"
										style="width: {barWidth}%"
									></div>
									<div class="relative">
										<span
											class="inline-flex size-5 items-center justify-center rounded-md text-[10px] font-semibold tabular-nums {rankBadgeClass(
												entry.rank
											)}"
										>
											{entry.rank}
										</span>
									</div>
									<div class="relative min-w-0 flex items-center gap-2">
										<img
											src={modelLogoSrc(entry.logo_url)}
											alt={entry.model_name}
											class="size-4.5 shrink-0 rounded-md object-cover ring-1 ring-black/[0.08] dark:ring-white/[0.1]"
											loading="lazy"
											on:error={fallbackModelLogo}
										/>
										<span class="truncate font-medium text-base-800 dark:text-base-200">
											{entry.model_name}
										</span>
									</div>
									<div
										class="relative text-right font-medium tabular-nums text-base-900 dark:text-white"
									>
										{formatNumber(entry.call_count)}
									</div>
								</div>
							{/each}
						</div>
					</div>
				{/if}
			</div>
		{/if}
	</div>
</Dropdown>
