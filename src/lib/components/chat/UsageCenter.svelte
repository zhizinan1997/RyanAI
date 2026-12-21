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
	let cachedUsageSummaryAccount = '';
	let usageSummaryRequest: Promise<UsageSummary | null> | null = null;
	let usageSummaryRequestAccount = '';
</script>

<script lang="ts">
	import { getContext, onDestroy, onMount } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import { toast } from 'svelte-sonner';

	import { user } from '$lib/stores';
	import { getAccessToken, hasSession } from '$lib/stores/session';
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

	// Browser sign-ins keep their token in an HttpOnly cookie, so the cache is keyed by account.
	const currentAccount = () => (hasSession() ? ($user?.id ?? '') : '');

	const hasFreshUsageSummary = (account: string) =>
		!!cachedUsageSummary &&
		cachedUsageSummaryAccount === account &&
		Date.now() - cachedUsageSummaryAt < USAGE_SUMMARY_CACHE_TTL;

	const loadUsageSummary = async ({
		force = false,
		showSpinner = true
	}: UsageSummaryLoadOptions = {}) => {
		const account = currentAccount();
		if (!account) {
			summary = null;
			return null;
		}

		if (!force && hasFreshUsageSummary(account)) {
			summary = cachedUsageSummary;
			error = '';
			return summary;
		}

		if (usageSummaryRequest && usageSummaryRequestAccount === account) {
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

		const requestAccount = account;
		usageSummaryRequestAccount = requestAccount;
		const request = getMyUsageSummary(getAccessToken())
			.then((res) => {
				if (!res) {
					return null;
				}
				cachedUsageSummary = res;
				cachedUsageSummaryAt = Date.now();
				cachedUsageSummaryAccount = requestAccount;
				if (currentAccount() === requestAccount) {
					summary = res;
					error = '';
				}
				return res;
			})
			.catch((err) => {
				console.error('Failed to load usage summary:', err);
				if (!summary && currentAccount() === requestAccount) {
					error = `${err}`;
				}
				return null;
			})
			.finally(() => {
				if (usageSummaryRequest === request) {
					usageSummaryRequest = null;
					usageSummaryRequestAccount = '';
				}
				loading = false;
			});

		usageSummaryRequest = request;
		return usageSummaryRequest;
	};

	const loadCheckinConfig = async () => {
		if (!hasSession()) {
			checkinEnabled = false;
			checkedInToday = true;
			return;
		}

		const cfg = await getCheckinConfig(getAccessToken()).catch(() => null);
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
		const res = await submitCheckin(getAccessToken()).catch((err) => {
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

		const sessionUser = await getSessionUser(getAccessToken()).catch(() => null);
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

	// Top three ranks stand out by weight, not colour.
	const rankClass = (rank: number) =>
		rank <= 3 ? 'font-semibold text-base-900 dark:text-white' : 'text-base-400 dark:text-base-500';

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
	contentClass="w-[min(380px,calc(100vw-2rem))] overflow-y-auto overscroll-contain scrollbar-hidden rounded-2xl border border-base-100 bg-base-0 p-4 shadow-lg dark:border-base-800 dark:bg-base-850"
	onOpenChange={(state) => {
		if (state) {
			// The balance changes with every message, so refetch on open; a cached
			// summary stays on screen until the fresh one arrives.
			loadUsageSummary({ force: true, showSpinner: !summary });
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

	<div slot="content" class="flex flex-col text-xs text-base-900 dark:text-base-100">
		<!-- Balance and daily check-in -->
		<div class="flex items-end justify-between gap-3">
			<div class="min-w-0">
				<div class="flex items-center gap-1.5 text-[11px] text-base-500 dark:text-base-400">
					<span>{$i18n.t('Credit')}</span>
					{#if loading}
						<Spinner className="size-3 text-base-400" />
					{/if}
				</div>
				<div
					class="mt-1.5 truncate text-[1.75rem] font-semibold leading-none tracking-[-0.03em] tabular-nums text-base-950 dark:text-white"
				>
					{formatCredit(summary?.credit)}
				</div>
			</div>

			{#if checkinEnabled}
				{#if checkedInToday}
					<span
						class="inline-flex shrink-0 items-center gap-1 text-[11px] text-base-500 dark:text-base-400"
					>
						<CheckCircle className="size-3.5" strokeWidth="1.8" />
						{$i18n.t('Checked in today')}
					</span>
				{:else}
					<Tooltip content={$i18n.t('Get a weighted random credit reward')}>
						<button
							type="button"
							class="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-full bg-base-950 px-3 text-xs font-medium text-white transition hover:bg-base-800 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-65 dark:bg-white dark:text-base-950 dark:hover:bg-base-100"
							disabled={checkinLoading}
							on:click={checkin}
						>
							{#if checkinLoading}
								<Spinner className="size-3" />
							{:else}
								<Calendar className="size-3.5" strokeWidth="1.8" />
							{/if}
							{$i18n.t('Check in')}
						</button>
					</Tooltip>
				{/if}
			{/if}
		</div>

		<div class="my-3.5 border-t border-base-100 dark:border-base-800"></div>

		<!-- Period -->
		<div class="flex items-center gap-1">
			{#each periodOptions as option}
				<button
					type="button"
					class="rounded-lg px-2.5 py-1 font-medium transition {selectedPeriod === option.key
						? 'bg-base-100 text-base-950 dark:bg-base-800 dark:text-white'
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
			<div class="py-6 text-center text-[11px] text-red-600 dark:text-red-400">{error}</div>
		{:else if loading && !summary}
			<div class="py-8">
				<Spinner className="mx-auto size-5 text-base-400" />
			</div>
		{:else if currentPeriod}
			<!-- Usage of the period -->
			<div class="mt-3 grid grid-cols-3 gap-3">
				<div class="min-w-0">
					<div class="truncate text-[11px] text-base-500 dark:text-base-400">
						{$i18n.t('Credit used')}
					</div>
					<div
						class="mt-1 truncate text-base font-semibold leading-tight tracking-[-0.02em] tabular-nums text-base-950 dark:text-white"
					>
						{formatCredit(currentPeriod.credit_used)}
					</div>
				</div>
				<div class="min-w-0">
					<div class="truncate text-[11px] text-base-500 dark:text-base-400">
						{$i18n.t('Conversations')}
					</div>
					<div
						class="mt-1 truncate text-base font-semibold leading-tight tracking-[-0.02em] tabular-nums text-base-950 dark:text-white"
					>
						{formatNumber(currentPeriod.conversation_count)}
					</div>
				</div>
				<div class="min-w-0">
					<div class="truncate text-[11px] text-base-500 dark:text-base-400">
						{$i18n.t('Tokens')}
					</div>
					<div
						class="mt-1 truncate text-base font-semibold leading-tight tracking-[-0.02em] tabular-nums text-base-950 dark:text-white"
					>
						{formatNumber(currentPeriod.total_tokens)}
					</div>
				</div>
			</div>

			{#if isEmpty}
				<div class="mt-3 text-[11px] text-base-400 dark:text-base-500">
					{$i18n.t('No usage yet')}
				</div>
			{:else}
				<!-- Input / Output ratio -->
				<div class="mt-3 flex h-1 w-full overflow-hidden rounded-full bg-base-100 dark:bg-base-800">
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
				<div class="mt-2 flex items-center gap-4 text-[11px] text-base-500 dark:text-base-400">
					<div class="flex items-center gap-1.5">
						<span class="size-1.5 rounded-full bg-base-900 dark:bg-white"></span>
						<span>{$i18n.t('Input tokens')}</span>
						<span class="font-medium tabular-nums text-base-800 dark:text-base-200">
							{formatNumber(currentPeriod.input_tokens)}
						</span>
					</div>
					<div class="flex items-center gap-1.5">
						<span class="size-1.5 rounded-full bg-base-400 dark:bg-base-500"></span>
						<span>{$i18n.t('Output tokens')}</span>
						<span class="font-medium tabular-nums text-base-800 dark:text-base-200">
							{formatNumber(currentPeriod.output_tokens)}
						</span>
					</div>
				</div>
			{/if}

			<div class="my-3.5 border-t border-base-100 dark:border-base-800"></div>

			<!-- Leaderboards -->
			<div class="flex items-center justify-between gap-2">
				<div class="flex items-center gap-3">
					<button
						type="button"
						class="text-xs font-medium transition {leaderboardTab === 'users'
							? 'text-base-950 dark:text-white'
							: 'text-base-400 hover:text-base-700 dark:text-base-500 dark:hover:text-base-200'}"
						on:click={() => {
							leaderboardTab = 'users';
						}}
					>
						{$i18n.t('User leaderboard')}
					</button>
					<button
						type="button"
						class="text-xs font-medium transition {leaderboardTab === 'models'
							? 'text-base-950 dark:text-white'
							: 'text-base-400 hover:text-base-700 dark:text-base-500 dark:hover:text-base-200'}"
						on:click={() => {
							leaderboardTab = 'models';
						}}
					>
						{$i18n.t('Model calls')}
					</button>
				</div>
				<span class="text-[10px] text-base-400 dark:text-base-500">
					{$i18n.t('Top {{count}}', { count: leaderboardTab === 'users' ? 10 : 5 })}
				</span>
			</div>

			{#if leaderboardTab === 'users'}
				{#if userLeaderboardTop.length === 0}
					<div class="py-5 text-center text-[11px] text-base-400 dark:text-base-500">
						{$i18n.t('No leaderboard yet')}
					</div>
				{:else}
					<div
						class="mt-2 grid grid-cols-[1.25rem_minmax(0,1fr)_3.5rem_4.5rem] gap-2 px-1.5 text-[10px] text-base-400 dark:text-base-500"
					>
						<div>#</div>
						<div>{$i18n.t('User')}</div>
						<div class="truncate text-right">{$i18n.t('Conversations')}</div>
						<div class="text-right">{$i18n.t('Tokens')}</div>
					</div>
					<div class="mt-1 flex flex-col">
						{#each userLeaderboardTop as entry (entry.rank)}
							<div
								class="grid grid-cols-[1.25rem_minmax(0,1fr)_3.5rem_4.5rem] items-center gap-2 rounded-md px-1.5 py-1.5 {entry.is_current_user
									? 'bg-base-50 font-medium text-base-950 dark:bg-base-800/60 dark:text-white'
									: 'text-base-700 dark:text-base-300'}"
							>
								<div class="tabular-nums text-[11px] {rankClass(entry.rank)}">{entry.rank}</div>
								<div class="min-w-0 flex items-center gap-1.5">
									<span class="truncate">{entry.display_name}</span>
									{#if entry.is_current_user}
										<span class="shrink-0 text-[10px] font-normal text-base-400 dark:text-base-500">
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
							<div class="my-1 border-t border-dashed border-base-100 dark:border-base-800"></div>
							<div
								class="grid grid-cols-[1.25rem_minmax(0,1fr)_3.5rem_4.5rem] items-center gap-2 rounded-md bg-base-50 px-1.5 py-1.5 font-medium text-base-950 dark:bg-base-800/60 dark:text-white"
							>
								<div class="tabular-nums text-[11px] text-base-500 dark:text-base-400">
									{currentUserLeaderboardEntry.rank}
								</div>
								<div class="min-w-0 flex items-center gap-1.5">
									<span class="truncate">{currentUserLeaderboardEntry.display_name}</span>
									<span class="shrink-0 text-[10px] font-normal text-base-400 dark:text-base-500">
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
				{/if}
			{:else if modelLeaderboard.length === 0}
				<div class="py-5 text-center text-[11px] text-base-400 dark:text-base-500">
					{$i18n.t('No model calls yet')}
				</div>
			{:else}
				<div
					class="mt-2 grid grid-cols-[1.25rem_minmax(0,1fr)_3.5rem] gap-2 px-1.5 text-[10px] text-base-400 dark:text-base-500"
				>
					<div>#</div>
					<div>{$i18n.t('Model')}</div>
					<div class="text-right">{$i18n.t('Calls')}</div>
				</div>
				<div class="mt-1 flex flex-col">
					{#each modelLeaderboard as entry (entry.rank)}
						{@const barWidth = Math.max(
							4,
							Math.round(((entry.call_count ?? 0) / maxModelCalls) * 100)
						)}
						<div
							class="grid grid-cols-[1.25rem_minmax(0,1fr)_3.5rem] items-center gap-2 px-1.5 py-1.5 text-base-700 dark:text-base-300"
						>
							<div class="tabular-nums text-[11px] {rankClass(entry.rank)}">{entry.rank}</div>
							<div class="min-w-0">
								<div class="flex min-w-0 items-center gap-2">
									<img
										src={modelLogoSrc(entry.logo_url)}
										alt={entry.model_name}
										class="size-4 shrink-0 rounded object-cover"
										loading="lazy"
										on:error={fallbackModelLogo}
									/>
									<span class="truncate text-base-800 dark:text-base-200">{entry.model_name}</span>
								</div>
								<div class="mt-1 h-0.5 rounded-full bg-base-100 dark:bg-base-800">
									<div
										class="h-full rounded-full bg-base-400 dark:bg-base-500"
										style="width: {barWidth}%"
									></div>
								</div>
							</div>
							<div class="text-right font-medium tabular-nums text-base-900 dark:text-white">
								{formatNumber(entry.call_count)}
							</div>
						</div>
					{/each}
				</div>
			{/if}
		{/if}
	</div>
</Dropdown>
