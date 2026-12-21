<script context="module" lang="ts">
	import { writable } from 'svelte/store';

	const READ_KEY = 'readNotificationIds';
	// Older builds kept "ignored" notifications apart; they count as read now.
	const LEGACY_IGNORED_KEY = 'ignoredNotificationIds';
	const MAX_STORED_IDS = 500;

	const loadIds = (key: string): string[] => {
		try {
			const value = JSON.parse(localStorage.getItem(key) ?? '[]');
			return Array.isArray(value) ? value.filter((id) => typeof id === 'string') : [];
		} catch {
			return [];
		}
	};

	// Shared by every bell on the page (split panes render more than one navbar).
	const readIds = writable<string[]>([]);
	let readIdsLoaded = false;

	const ensureReadIdsLoaded = () => {
		if (readIdsLoaded || typeof localStorage === 'undefined') return;
		readIdsLoaded = true;
		readIds.set(Array.from(new Set([...loadIds(READ_KEY), ...loadIds(LEGACY_IGNORED_KEY)])));
	};

	const addReadIds = (ids: string[]) => {
		readIds.update((current) => {
			const next = Array.from(new Set([...ids, ...current])).slice(0, MAX_STORED_IDS);
			localStorage.setItem(READ_KEY, JSON.stringify(next));
			return next;
		});
	};
</script>

<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onDestroy, onMount } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import DOMPurify from 'dompurify';
	import { marked } from 'marked';
	import dayjs from 'dayjs';

	import { getNotifications } from '$lib/apis/configs';
	import type { Notification } from '$lib/types';
	import { notifications } from '$lib/stores';

	import AppNotification from '$lib/components/icons/AppNotification.svelte';
	import InfoCircle from '$lib/components/icons/InfoCircle.svelte';
	import CheckCircle from '$lib/components/icons/CheckCircle.svelte';
	import ExclamationTriangle from '$lib/components/icons/ExclamationTriangle.svelte';
	import ExclamationCircle from '$lib/components/icons/ExclamationCircle.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	const i18n: Writable<i18nType> = getContext('i18n');

	let show = false;
	let showDetail = false;
	let loading = false;
	let loaded = false;
	let error = '';
	let selectedNotification: Notification | null = null;

	const typeStyles = {
		info: {
			icon: InfoCircle,
			tile: 'bg-sky-500/10 text-sky-600 dark:bg-sky-400/10 dark:text-sky-400',
			label: 'Info'
		},
		success: {
			icon: CheckCircle,
			tile: 'bg-emerald-500/10 text-emerald-600 dark:bg-emerald-400/10 dark:text-emerald-400',
			label: 'Success'
		},
		warning: {
			icon: ExclamationTriangle,
			tile: 'bg-amber-500/10 text-amber-600 dark:bg-amber-400/10 dark:text-amber-400',
			label: 'Warning'
		},
		error: {
			icon: ExclamationCircle,
			tile: 'bg-rose-500/10 text-rose-600 dark:bg-rose-400/10 dark:text-rose-400',
			label: 'Error'
		}
	};

	const getTypeStyle = (type?: string) =>
		typeStyles[(type ?? 'info').toLowerCase() as keyof typeof typeStyles] ?? typeStyles.info;

	const refresh = async () => {
		loading = true;
		try {
			const res = await getNotifications(getAccessToken(), 1, 100, false);
			// A network failure comes back as null rather than an error.
			if (!res) throw new Error('No response');
			notifications.set(res.items ?? []);
			error = '';
		} catch (e) {
			console.error('Failed to load notifications:', e);
			error = typeof e === 'string' ? e : $i18n.t('Failed to load notifications');
		} finally {
			loading = false;
			loaded = true;
		}
	};

	const timestampOf = (notification: Notification) =>
		notification.published_at ?? notification.created_at;

	// Same compact style as the inbox: "now", "5m", "3h", "2d", then a date.
	const shortTime = (timestamp?: number | null) => {
		if (!timestamp) return '';
		const date = dayjs(timestamp * 1000);
		const minutes = Math.max(0, dayjs().diff(date, 'minute'));
		if (minutes < 1) return $i18n.t('Now');
		if (minutes >= 7 * 24 * 60) {
			return date
				.locale($i18n.language)
				.format(date.isSame(dayjs(), 'year') ? 'MMM D' : 'YYYY-MM-DD');
		}
		const unit = minutes < 60 ? 'minute' : minutes < 24 * 60 ? 'hour' : 'day';
		const value = unit === 'minute' ? minutes : Math.floor(minutes / (unit === 'hour' ? 60 : 1440));
		return new Intl.NumberFormat($i18n.language, {
			style: 'unit',
			unit,
			unitDisplay: 'narrow'
		}).format(value);
	};

	const fullTime = (timestamp?: number | null) =>
		timestamp
			? dayjs(timestamp * 1000)
					.locale($i18n.language)
					.format('YYYY-MM-DD HH:mm')
			: '';

	const getPreviewText = (content?: string | null) =>
		(content ?? '')
			.replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
			.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
			.replace(/[`*_~>#|]/g, ' ')
			.replace(/^\s*[-+]\s+/gm, '')
			.replace(/\s+/g, ' ')
			.trim();

	// Notifications that require acknowledgement stay unread until "I have read" is chosen.
	const requiresAck = (notification: Notification) => notification.dismissible === false;

	const markAllRead = () => {
		addReadIds(
			($notifications ?? [])
				.filter((notification) => !requiresAck(notification))
				.map((notification) => notification.id)
		);
	};

	const openDetail = (notification: Notification) => {
		selectedNotification = notification;
		if (!requiresAck(notification)) {
			addReadIds([notification.id]);
		}
		show = false;
		showDetail = true;
	};

	const onVisibilityChange = () => {
		if (document.visibilityState === 'visible') {
			refresh();
		}
	};

	$: items = $notifications ?? [];
	$: unreadIds = new Set(
		items.filter((notification) => !$readIds.includes(notification.id)).map((n) => n.id)
	);
	$: unreadCount = unreadIds.size;
	$: canMarkAllRead = items.some(
		(notification) => unreadIds.has(notification.id) && !requiresAck(notification)
	);

	// Links in a notification open in a new tab instead of leaving the chat.
	$: selectedDetailHtml = selectedNotification
		? DOMPurify.sanitize(
				marked.parse(selectedNotification.content ?? '', {
					async: false,
					breaks: true,
					gfm: true
				}) as string
			).replace(/<a /g, '<a target="_blank" rel="noopener noreferrer" ')
		: '';
	$: selectedUnread = selectedNotification ? unreadIds.has(selectedNotification.id) : false;

	onMount(() => {
		ensureReadIdsLoaded();
		if (($notifications ?? []).length === 0) {
			refresh();
		} else {
			loaded = true;
		}
		document.addEventListener('visibilitychange', onVisibilityChange);
	});

	onDestroy(() => {
		document.removeEventListener('visibilitychange', onVisibilityChange);
	});
</script>

<Dropdown
	bind:show
	align="end"
	side="bottom"
	sideOffset={8}
	role="dialog"
	ariaLabel={$i18n.t('Notifications')}
	maxHeight="min(32rem, calc(100dvh - 5rem))"
	contentClass="w-[min(360px,calc(100vw-2rem))] overscroll-contain scrollbar-hidden rounded-2xl border border-base-100 bg-base-0 shadow-lg dark:border-base-800 dark:bg-base-850"
	onOpenChange={(state) => {
		if (state) {
			refresh();
		}
	}}
>
	<Tooltip content={$i18n.t('Notifications')}>
		<button
			class="relative flex size-9 cursor-pointer items-center justify-center rounded-xl transition-colors {show
				? 'bg-base-100/80 text-base-950 dark:bg-base-850 dark:text-white'
				: 'hover:bg-base-100/60 dark:hover:bg-base-850'}"
			aria-label={unreadCount > 0
				? `${$i18n.t('Notifications')} (${unreadCount})`
				: $i18n.t('Notifications')}
			type="button"
		>
			<div class="m-auto self-center translate-y-px">
				<AppNotification className="size-5" strokeWidth="1.45" />
			</div>
			{#if unreadCount > 0}
				<span
					class="pointer-events-none absolute end-0.5 top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-500 px-1 text-[10px] font-medium leading-none tabular-nums text-white ring-2 ring-base-0 dark:ring-base-900"
				>
					{unreadCount > 99 ? '99+' : unreadCount}
				</span>
			{/if}
		</button>
	</Tooltip>

	<div slot="content" class="flex flex-col text-xs">
		<!-- Header: stays in view while the list scrolls -->
		<div
			class="sticky top-0 z-10 flex items-center justify-between gap-2 bg-base-0 px-4 pb-2 pt-3.5 dark:bg-base-850"
		>
			<div class="flex min-w-0 items-baseline gap-2">
				<span class="text-sm font-medium text-base-900 dark:text-base-100">
					{$i18n.t('Notifications')}
				</span>
				{#if unreadCount > 0}
					<span class="text-[11px] tabular-nums text-base-400 dark:text-base-500">
						{$i18n.t('{{count}} unread', { count: unreadCount })}
					</span>
				{/if}
				{#if loading && loaded}
					<Spinner className="size-3 self-center text-base-400" />
				{/if}
			</div>

			{#if canMarkAllRead}
				<button
					type="button"
					class="shrink-0 text-[11px] text-base-500 transition-colors hover:text-base-900 dark:text-base-400 dark:hover:text-base-100"
					on:click={markAllRead}
				>
					{$i18n.t('Mark all as read')}
				</button>
			{/if}
		</div>

		{#if !loaded}
			<div class="flex items-center justify-center py-12">
				<Spinner className="size-4 text-base-400" />
			</div>
		{:else if error && items.length === 0}
			<div class="flex flex-col items-center gap-1.5 px-4 py-10 text-center">
				<div class="text-red-600 dark:text-red-400">{error}</div>
				<button
					type="button"
					class="text-base-500 transition-colors hover:text-base-900 dark:text-base-400 dark:hover:text-base-100"
					on:click={refresh}
				>
					{$i18n.t('Retry')}
				</button>
			</div>
		{:else if items.length === 0}
			<div class="flex flex-col items-center gap-2.5 px-4 pb-12 pt-9 text-center">
				<div
					class="flex size-10 items-center justify-center rounded-full bg-base-50 text-base-400 dark:bg-base-800 dark:text-base-500"
				>
					<AppNotification className="size-5" strokeWidth="1.5" />
				</div>
				<div class="text-base-500 dark:text-base-400">{$i18n.t('No notifications')}</div>
			</div>
		{:else}
			<div class="px-1.5 pb-1.5">
				{#each items as notification (notification.id)}
					{@const style = getTypeStyle(notification.type)}
					{@const unread = unreadIds.has(notification.id)}
					{@const preview = getPreviewText(notification.content)}
					<button
						type="button"
						class="group flex w-full items-start gap-2.5 rounded-xl px-2.5 py-2.5 text-start transition-colors duration-75 hover:bg-base-50 focus-visible:bg-base-50 dark:hover:bg-base-800/70 dark:focus-visible:bg-base-800/70"
						on:click={() => openDetail(notification)}
					>
						<span
							class="relative mt-px flex size-7 shrink-0 items-center justify-center rounded-lg {style.tile}"
						>
							<svelte:component this={style.icon} className="size-4" strokeWidth="1.75" />
						</span>

						<span class="min-w-0 flex-1">
							<span class="flex items-center gap-2">
								<span
									class="min-w-0 flex-1 truncate text-[0.8125rem] leading-5 {unread
										? 'font-medium text-base-900 dark:text-base-50'
										: 'text-base-600 dark:text-base-300'}"
								>
									{notification.title || preview || $i18n.t('Notification details')}
								</span>
								<time
									class="shrink-0 text-[11px] leading-5 tabular-nums text-base-400 dark:text-base-500"
									datetime={dayjs(timestampOf(notification) * 1000).toISOString()}
									title={fullTime(timestampOf(notification))}
								>
									{shortTime(timestampOf(notification))}
								</time>
								{#if unread}
									<span
										class="size-1.5 shrink-0 rounded-full bg-sky-500 dark:bg-sky-400"
										aria-label={$i18n.t('Unread')}
									></span>
								{/if}
							</span>

							{#if notification.title && preview}
								<span
									class="mt-0.5 line-clamp-2 leading-[1.125rem] {unread
										? 'text-base-500 dark:text-base-400'
										: 'text-base-400 dark:text-base-500'}"
								>
									{preview}
								</span>
							{/if}

							{#if unread && requiresAck(notification)}
								<span
									class="mt-1.5 inline-flex items-center rounded-md bg-amber-500/10 px-1.5 py-0.5 text-[10px] leading-none text-amber-700 dark:bg-amber-400/10 dark:text-amber-300"
								>
									{$i18n.t('Requires acknowledgement')}
								</span>
							{/if}
						</span>
					</button>
				{/each}
			</div>
		{/if}
	</div>
</Dropdown>

{#if selectedNotification}
	{@const detailStyle = getTypeStyle(selectedNotification.type)}
	<Modal bind:show={showDetail} size="sm" ariaLabel={$i18n.t('Notification details')}>
		<div class="px-5 pb-5 pt-4">
			<div class="flex items-center justify-between gap-3">
				<div class="flex min-w-0 items-center gap-2 text-xs">
					<span
						class="inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 {detailStyle.tile}"
					>
						<svelte:component this={detailStyle.icon} className="size-3.5" strokeWidth="1.75" />
						{$i18n.t(detailStyle.label)}
					</span>
					<span class="truncate tabular-nums text-base-400 dark:text-base-500">
						{fullTime(timestampOf(selectedNotification))}
					</span>
				</div>

				<button
					type="button"
					class="flex size-7 shrink-0 items-center justify-center rounded-lg text-base-400 transition hover:bg-base-50 hover:text-base-700 dark:text-base-500 dark:hover:bg-base-850 dark:hover:text-base-200"
					aria-label={$i18n.t('Close')}
					on:click={() => {
						showDetail = false;
					}}
				>
					<XMark className="size-4" />
				</button>
			</div>

			<h2 class="mt-3 text-base font-medium leading-snug text-base-900 dark:text-base-50">
				{selectedNotification.title || $i18n.t('Notification details')}
			</h2>

			{#if selectedDetailHtml}
				<div
					class="markdown-prose mt-2 max-h-[55vh] overflow-y-auto pe-1 text-base-600 scrollbar-hover dark:text-base-300"
				>
					{@html selectedDetailHtml}
				</div>
			{/if}

			<div class="mt-5 flex justify-end">
				{#if requiresAck(selectedNotification) && selectedUnread}
					<button
						type="button"
						class="flex h-8 items-center justify-center rounded-lg bg-base-900 px-4 text-xs text-base-0 transition hover:bg-base-1000 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
						on:click={() => {
							if (selectedNotification) {
								addReadIds([selectedNotification.id]);
							}
							showDetail = false;
						}}
					>
						{$i18n.t('I have read')}
					</button>
				{:else}
					<button
						type="button"
						class="flex h-8 items-center justify-center rounded-lg bg-base-100 px-4 text-xs text-base-800 transition hover:bg-base-100/70 dark:bg-base-850 dark:text-base-0 dark:hover:bg-base-850/60"
						on:click={() => {
							showDetail = false;
						}}
					>
						{$i18n.t('Close')}
					</button>
				{/if}
			</div>
		</div>
	</Modal>
{/if}
