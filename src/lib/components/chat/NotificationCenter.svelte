<script lang="ts">
	import { getContext, onMount } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import DOMPurify from 'dompurify';
	import { marked } from 'marked';

	import { getNotifications } from '$lib/apis/configs';
	import type { Notification } from '$lib/types';
	import { notifications } from '$lib/stores';

	import AppNotification from '$lib/components/icons/AppNotification.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import Pagination from '$lib/components/common/Pagination.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	const i18n: Writable<i18nType> = getContext('i18n');

	const READ_KEY = 'readNotificationIds';
	const IGNORED_KEY = 'ignoredNotificationIds';
	const limit = 5;

	let show = false;
	let showDetail = false;
	let mounted = false;
	let loading = false;
	let page = 1;
	let previousPage = page;
	let total = 0;
	let items: Notification[] = [];
	let selectedNotification: Notification | null = null;
	let readIds: string[] = [];
	let ignoredIds: string[] = [];

	const badgeStyles: Record<string, { pill: string; dot: string }> = {
		info: {
			pill: 'border-blue-500/15 bg-blue-500/8 text-blue-700 dark:border-blue-400/20 dark:bg-blue-400/12 dark:text-blue-300',
			dot: 'bg-blue-500 dark:bg-blue-400'
		},
		success: {
			pill: 'border-emerald-500/15 bg-emerald-500/8 text-emerald-700 dark:border-emerald-400/20 dark:bg-emerald-400/12 dark:text-emerald-300',
			dot: 'bg-emerald-500 dark:bg-emerald-400'
		},
		warning: {
			pill: 'border-amber-500/20 bg-amber-500/10 text-amber-700 dark:border-amber-400/20 dark:bg-amber-400/12 dark:text-amber-300',
			dot: 'bg-amber-500 dark:bg-amber-400'
		},
		error: {
			pill: 'border-rose-500/20 bg-rose-500/10 text-rose-700 dark:border-rose-400/20 dark:bg-rose-400/12 dark:text-rose-300',
			dot: 'bg-rose-500 dark:bg-rose-400'
		}
	};

	const getBadgeStyle = (type?: string) =>
		badgeStyles[(type ?? 'info').toLowerCase()] ?? badgeStyles.info;

	const getStoredIds = (key: string): string[] => {
		try {
			return JSON.parse(localStorage.getItem(key) ?? '[]');
		} catch {
			return [];
		}
	};

	const setStoredIds = (key: string, ids: string[]) => {
		localStorage.setItem(key, JSON.stringify(Array.from(new Set(ids))));
	};

	const loadLocalState = () => {
		readIds = getStoredIds(READ_KEY);
		ignoredIds = getStoredIds(IGNORED_KEY);
	};

	const refreshSummary = async () => {
		const res = await getNotifications(localStorage.token, 1, 100, false);
		notifications.set(res.items);
	};

	const refreshList = async () => {
		loading = true;
		const res = await getNotifications(localStorage.token, page, limit, false).catch((error) => {
			console.error('Failed to load notifications:', error);
			return null;
		});
		if (res) {
			items = res.items;
			total = res.total;
			page = res.page;
			previousPage = res.page;
		}
		loading = false;
	};

	const refreshNotifications = async () => {
		await Promise.all([refreshList(), refreshSummary().catch((error) => console.error(error))]);
	};

	const typeLabel = (type: string) => {
		if (type?.toLowerCase() === 'success') return $i18n.t('Success');
		if (type?.toLowerCase() === 'warning') return $i18n.t('Warning');
		if (type?.toLowerCase() === 'error') return $i18n.t('Error');
		return $i18n.t('Info');
	};

	const formatDate = (timestamp?: number | null) => {
		if (!timestamp) return '';
		return new Intl.DateTimeFormat(undefined, {
			month: '2-digit',
			day: '2-digit',
			hour: '2-digit',
			minute: '2-digit'
		}).format(new Date(timestamp * 1000));
	};

	const formatFullDate = (timestamp?: number | null) => {
		if (!timestamp) return '';
		return new Intl.DateTimeFormat(undefined, {
			year: 'numeric',
			month: '2-digit',
			day: '2-digit',
			hour: '2-digit',
			minute: '2-digit'
		}).format(new Date(timestamp * 1000));
	};

	const getPreviewText = (content?: string | null) =>
		(content ?? '')
			.replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
			.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
			.replace(/[`*_~>#-]/g, ' ')
			.replace(/\s+/g, ' ')
			.trim();

	const isUnread = (notification: Notification) =>
		notification.active &&
		!readIds.includes(notification.id) &&
		!ignoredIds.includes(notification.id);

	const markIgnored = (notification: Notification) => {
		if (!notification.dismissible) return;
		ignoredIds = Array.from(new Set([notification.id, ...ignoredIds]));
		setStoredIds(IGNORED_KEY, ignoredIds);
	};

	const markRead = (notification: Notification) => {
		readIds = Array.from(new Set([notification.id, ...readIds]));
		setStoredIds(READ_KEY, readIds);
	};

	const markAllRead = () => {
		const activeIds = ($notifications ?? [])
			.filter((notification) => notification.active)
			.map((notification) => notification.id);
		const pageIds = items
			.filter((notification) => notification.active)
			.map((notification) => notification.id);
		readIds = Array.from(new Set([...readIds, ...activeIds, ...pageIds]));
		setStoredIds(READ_KEY, readIds);
	};

	const openDetail = (notification: Notification) => {
		selectedNotification = notification;
		show = false;
		showDetail = true;
	};

	$: unreadCount = ($notifications ?? []).filter(
		(notification) =>
			notification.active &&
			!readIds.includes(notification.id) &&
			!ignoredIds.includes(notification.id)
	).length;

	$: selectedDetailHtml = selectedNotification
		? DOMPurify.sanitize(
				marked.parse(selectedNotification.content ?? '', {
					async: false,
					breaks: true,
					gfm: true
				}) as string
			)
		: '';

	$: if (mounted && page !== previousPage) {
		previousPage = page;
		refreshList();
	}

	onMount(async () => {
		mounted = true;
		loadLocalState();
		if (($notifications ?? []).length === 0) {
			await refreshSummary().catch((error) => console.error(error));
		}
	});
</script>

<Dropdown
	bind:show
	align="end"
	side="bottom"
	sideOffset={8}
	maxHeight="min(34rem, calc(100dvh - 5rem))"
	contentClass="w-[min(380px,calc(100vw-2rem))] rounded-2xl border border-black/[0.08] bg-white/[0.94] p-2.5 backdrop-blur-2xl shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_24px_64px_-18px_rgba(15,23,42,0.22),0_4px_16px_-6px_rgba(15,23,42,0.08)] dark:border-white/[0.1] dark:bg-[#141518]/[0.94] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.07),0_28px_72px_-16px_rgba(0,0,0,0.72)]"
	onOpenChange={(state) => {
		if (state) {
			refreshNotifications();
		}
	}}
>
	<Tooltip content={$i18n.t('Notifications')}>
		<button
			class="relative flex size-9 cursor-pointer items-center justify-center rounded-xl transition-colors {show
				? 'bg-base-100/80 text-base-950 dark:bg-base-850 dark:text-white'
				: 'hover:bg-base-100/60 dark:hover:bg-base-850'}"
			aria-label={$i18n.t('Notifications')}
			type="button"
		>
			<div class="m-auto self-center translate-y-px">
				<AppNotification className="size-5" strokeWidth="1.45" />
			</div>
			{#if unreadCount > 0}
				<div
					class="pointer-events-none absolute right-1 top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-500 px-1 text-[10px] font-semibold leading-none tabular-nums text-white ring-2 ring-white dark:ring-base-900"
				>
					{unreadCount > 99 ? '99+' : unreadCount}
				</div>
			{/if}
		</button>
	</Tooltip>

	<div slot="content" class="flex flex-col gap-2">
		<!-- Header -->
		<div
			class="flex items-center justify-between gap-2 border-b border-black/[0.05] px-1.5 pb-2 pt-0.5 dark:border-white/[0.06]"
		>
			<div class="flex items-center gap-2">
				<span class="text-xs font-semibold text-base-950 dark:text-white">
					{$i18n.t('Notifications')}
				</span>
				{#if unreadCount > 0}
					<span
						class="inline-flex h-4.5 min-w-4.5 items-center justify-center rounded-full bg-base-950 px-1.5 text-[10px] font-medium tabular-nums text-white dark:bg-white dark:text-base-950"
					>
						{unreadCount > 99 ? '99+' : unreadCount}
					</span>
				{/if}
			</div>

			{#if unreadCount > 0}
				<button
					type="button"
					class="rounded-md px-1.5 py-0.5 text-[11px] font-medium text-base-500 transition-colors hover:bg-black/[0.04] hover:text-base-900 dark:text-base-400 dark:hover:bg-white/[0.06] dark:hover:text-white"
					on:click={markAllRead}
				>
					{$i18n.t('Mark all as read')}
				</button>
			{/if}
		</div>

		{#if loading && items.length === 0}
			<div class="flex flex-col items-center justify-center gap-2 py-9 text-xs text-base-400">
				<Spinner className="size-4 text-base-400" />
				<span>{$i18n.t('Loading...')}</span>
			</div>
		{:else if items.length === 0}
			<div class="flex flex-col items-center justify-center gap-2.5 py-10 text-center">
				<div
					class="flex size-10 items-center justify-center rounded-2xl border border-black/[0.06] bg-black/[0.03] text-base-400 dark:border-white/[0.08] dark:bg-white/[0.04] dark:text-base-500"
				>
					<AppNotification className="size-5" strokeWidth="1.5" />
				</div>
				<div class="text-xs text-base-500 dark:text-base-400">
					{$i18n.t('No notifications')}
				</div>
			</div>
		{:else}
			<div class="flex max-h-[370px] flex-col gap-1.5 overflow-y-auto pr-0.5 scrollbar-hover">
				{#each items as notification (notification.id)}
					{@const unread = isUnread(notification)}
					{@const style = getBadgeStyle(notification.type)}
					{@const preview = getPreviewText(notification.content)}
					{@const ignored = ignoredIds.includes(notification.id)}
					<!-- svelte-ignore a11y-no-noninteractive-element-to-interactive-role -->
					<div
						role="button"
						tabindex="0"
						on:click={() => openDetail(notification)}
						on:keydown={(e) => {
							if (e.key === 'Enter' || e.key === ' ') {
								e.preventDefault();
								openDetail(notification);
							}
						}}
						class="group/item cursor-pointer rounded-xl border p-2.5 text-left transition-all {unread
							? 'border-black/[0.07] bg-black/[0.025] hover:border-black/[0.11] hover:bg-black/[0.04] dark:border-white/[0.09] dark:bg-white/[0.04] dark:hover:border-white/[0.14] dark:hover:bg-white/[0.06]'
							: 'border-transparent bg-transparent hover:border-black/[0.05] hover:bg-black/[0.025] dark:hover:border-white/[0.06] dark:hover:bg-white/[0.03]'}"
					>
						<!-- Top Meta Row -->
						<div class="flex items-center justify-between gap-2">
							<div class="flex min-w-0 items-center gap-1.5">
								{#if unread}
									<span class="size-1.5 shrink-0 rounded-full bg-base-950 dark:bg-white"></span>
								{/if}
								<span
									class="inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium leading-none {style.pill}"
								>
									<span class="size-1 rounded-full {style.dot}"></span>
									{typeLabel(notification.type)}
								</span>
								{#if !notification.active}
									<span
										class="shrink-0 rounded-full border border-black/[0.06] bg-black/[0.03] px-1.5 py-0.5 text-[10px] font-medium leading-none text-base-500 dark:border-white/[0.08] dark:bg-white/[0.05] dark:text-base-400"
									>
										{$i18n.t('Archived')}
									</span>
								{/if}
							</div>

							<span class="shrink-0 text-[10.5px] tabular-nums text-base-400 dark:text-base-500">
								{formatDate(notification.published_at ?? notification.updated_at)}
							</span>
						</div>

						<!-- Title -->
						<div
							class="mt-1.5 line-clamp-1 text-[13px] leading-snug {unread
								? 'font-semibold text-base-950 dark:text-white'
								: 'font-medium text-base-700 dark:text-base-300'}"
						>
							{notification.title || preview || $i18n.t('Notification details')}
						</div>

						<!-- Content Preview -->
						{#if notification.title && preview}
							<div
								class="mt-0.5 line-clamp-2 text-xs leading-relaxed text-base-500 dark:text-base-400"
							>
								{preview}
							</div>
						{/if}

						<!-- Footer Actions -->
						<div class="mt-2 flex items-center justify-between gap-2">
							<span
								class="inline-flex items-center gap-1 text-[11px] font-medium text-base-400 transition-colors group-hover/item:text-base-800 dark:text-base-500 dark:group-hover/item:text-base-200"
							>
								{$i18n.t('View details')}
								<svg
									xmlns="http://www.w3.org/2000/svg"
									viewBox="0 0 16 16"
									fill="currentColor"
									class="size-3 transition-transform duration-150 group-hover/item:translate-x-0.5"
								>
									<path
										fill-rule="evenodd"
										d="M6.22 4.22a.75.75 0 0 1 1.06 0l3.25 3.25a.75.75 0 0 1 0 1.06l-3.25 3.25a.75.75 0 0 1-1.06-1.06L8.94 8 6.22 5.28a.75.75 0 0 1 0-1.06Z"
										clip-rule="evenodd"
									/>
								</svg>
							</span>

							{#if notification.dismissible}
								<button
									type="button"
									class="rounded-md px-2 py-0.5 text-[11px] font-medium transition-colors {ignored
										? 'text-base-400 dark:text-base-600'
										: 'text-base-500 hover:bg-black/[0.05] hover:text-base-900 dark:text-base-400 dark:hover:bg-white/[0.08] dark:hover:text-white'}"
									disabled={ignored}
									on:click|stopPropagation={() => markIgnored(notification)}
								>
									{ignored ? $i18n.t('Ignored') : $i18n.t('Ignore reminder')}
								</button>
							{/if}
						</div>
					</div>
				{/each}
			</div>

			{#if total > limit}
				<div class="border-t border-black/[0.05] pt-2 dark:border-white/[0.06]">
					<Pagination bind:page count={total} perPage={limit} />
				</div>
			{/if}
		{/if}
	</div>
</Dropdown>

{#if selectedNotification}
	{@const detailStyle = getBadgeStyle(selectedNotification.type)}
	{@const detailIgnored = ignoredIds.includes(selectedNotification.id)}
	<Modal
		bind:show={showDetail}
		size="sm"
		className="overflow-hidden rounded-[1.5rem] border border-black/[0.08] bg-white/[0.96] backdrop-blur-2xl shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_32px_90px_-24px_rgba(15,23,42,0.26)] dark:border-white/[0.1] dark:bg-[#141518]/[0.96] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.08),0_40px_100px_-20px_rgba(0,0,0,0.75)]"
	>
		<div class="p-6">
			<!-- Header -->
			<div class="flex items-center justify-between gap-3">
				<div class="flex items-center gap-2">
					<span
						class="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium leading-none {detailStyle.pill}"
					>
						<span class="size-1.5 rounded-full {detailStyle.dot}"></span>
						{typeLabel(selectedNotification.type)}
					</span>
					<span class="text-xs tabular-nums text-base-400 dark:text-base-500">
						{formatFullDate(selectedNotification.published_at ?? selectedNotification.updated_at)}
					</span>
				</div>

				<button
					type="button"
					aria-label={$i18n.t('Close')}
					on:click={() => {
						showDetail = false;
					}}
					class="inline-flex size-7 items-center justify-center rounded-full border border-black/[0.06] bg-black/[0.03] text-base-500 transition hover:bg-black/[0.07] hover:text-base-900 dark:border-white/[0.08] dark:bg-white/[0.05] dark:text-base-400 dark:hover:bg-white/[0.1] dark:hover:text-white"
				>
					<svg
						xmlns="http://www.w3.org/2000/svg"
						viewBox="0 0 20 20"
						fill="currentColor"
						class="size-3.5"
					>
						<path
							d="M6.28 5.22a.75.75 0 0 0-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 1 0 1.06 1.06L10 11.06l3.72 3.72a.75.75 0 1 0 1.06-1.06L11.06 10l3.72-3.72a.75.75 0 1 0-1.06-1.06L10 8.94 6.28 5.22Z"
						/>
					</svg>
				</button>
			</div>

			<!-- Title -->
			<h3
				class="mt-4 text-[1.15rem] font-semibold leading-snug tracking-[-0.02em] text-base-950 dark:text-white"
			>
				{selectedNotification.title || $i18n.t('Notification details')}
			</h3>

			<!-- Body -->
			<div
				class="notif-markdown mt-3 max-h-[52vh] overflow-y-auto pr-1 text-[0.875rem] leading-[1.72] text-base-600 dark:text-base-300"
			>
				{@html selectedDetailHtml}
			</div>

			<!-- Footer -->
			<div
				class="mt-6 flex items-center justify-end gap-2 border-t border-black/[0.06] pt-4 dark:border-white/[0.07]"
			>
				{#if selectedNotification.dismissible}
					<button
						type="button"
						disabled={detailIgnored}
						class="inline-flex h-8 items-center justify-center rounded-full border border-black/[0.08] px-3.5 text-xs font-medium text-base-600 transition hover:bg-black/[0.04] hover:text-base-950 disabled:cursor-not-allowed disabled:opacity-45 dark:border-white/[0.09] dark:text-base-300 dark:hover:bg-white/[0.06] dark:hover:text-white"
						on:click={() => {
							if (selectedNotification) {
								markIgnored(selectedNotification);
							}
							showDetail = false;
						}}
					>
						{detailIgnored ? $i18n.t('Ignored') : $i18n.t('Ignore reminder')}
					</button>
				{/if}
				<button
					type="button"
					class="inline-flex h-8 items-center justify-center rounded-full bg-base-950 px-4 text-xs font-medium text-white shadow-[0_6px_18px_-8px_rgba(0,0,0,0.5)] transition hover:bg-base-800 active:scale-[0.985] dark:bg-white dark:text-base-950 dark:hover:bg-base-100"
					on:click={() => {
						if (selectedNotification) {
							markRead(selectedNotification);
						}
						showDetail = false;
					}}
				>
					{$i18n.t('I have read')}
				</button>
			</div>
		</div>
	</Modal>
{/if}

<style>
	.notif-markdown :global(p) {
		margin: 0.5rem 0;
	}

	.notif-markdown :global(p:first-child) {
		margin-top: 0;
	}

	.notif-markdown :global(p:last-child) {
		margin-bottom: 0;
	}

	.notif-markdown :global(ul),
	.notif-markdown :global(ol) {
		margin: 0.75rem 0;
		padding-left: 0;
		list-style: none;
	}

	.notif-markdown :global(ul > li) {
		position: relative;
		padding-left: 1.1rem;
		margin: 0.45rem 0;
	}

	.notif-markdown :global(ul > li::before) {
		content: '';
		position: absolute;
		left: 0.1rem;
		top: 0.62em;
		width: 0.3rem;
		height: 0.3rem;
		border-radius: 999px;
		background: rgba(15, 23, 42, 0.32);
		box-shadow: 0 0 0 2.5px rgba(15, 23, 42, 0.06);
	}

	.notif-markdown :global(strong) {
		font-weight: 600;
		color: rgba(10, 10, 12, 0.94);
	}

	.notif-markdown :global(a) {
		color: rgba(10, 10, 12, 0.94);
		font-weight: 500;
		text-decoration: underline;
		text-decoration-color: rgba(15, 23, 42, 0.25);
		text-underline-offset: 3px;
	}

	.notif-markdown :global(code) {
		display: inline-block;
		padding: 0.03rem 0.38rem;
		margin: 0 0.06rem;
		border-radius: 0.35rem;
		border: 1px solid rgba(15, 23, 42, 0.09);
		background: rgba(255, 255, 255, 0.85);
		color: rgba(15, 23, 42, 0.88);
		font-size: 0.82em;
		font-weight: 500;
		white-space: nowrap;
	}

	.notif-markdown :global(blockquote) {
		position: relative;
		margin: 0.8rem 0;
		padding: 0.65rem 0.9rem 0.65rem 1rem;
		border: 1px solid rgba(15, 23, 42, 0.07);
		border-radius: 0.8rem;
		background: rgba(15, 23, 42, 0.03);
		font-size: 0.8125rem;
	}

	.notif-markdown :global(blockquote::before) {
		content: '';
		position: absolute;
		left: 0.38rem;
		top: 0.55rem;
		bottom: 0.55rem;
		width: 2px;
		border-radius: 999px;
		background: rgba(15, 23, 42, 0.22);
	}

	:global(.dark) .notif-markdown :global(ul > li::before) {
		background: rgba(255, 255, 255, 0.42);
		box-shadow: 0 0 0 2.5px rgba(255, 255, 255, 0.08);
	}

	:global(.dark) .notif-markdown :global(strong),
	:global(.dark) .notif-markdown :global(a) {
		color: rgba(255, 255, 255, 0.95);
	}

	:global(.dark) .notif-markdown :global(a) {
		text-decoration-color: rgba(255, 255, 255, 0.3);
	}

	:global(.dark) .notif-markdown :global(code) {
		border-color: rgba(255, 255, 255, 0.11);
		background: rgba(255, 255, 255, 0.07);
		color: rgba(248, 250, 252, 0.92);
	}

	:global(.dark) .notif-markdown :global(blockquote) {
		border-color: rgba(255, 255, 255, 0.08);
		background: rgba(255, 255, 255, 0.04);
	}

	:global(.dark) .notif-markdown :global(blockquote::before) {
		background: rgba(255, 255, 255, 0.28);
	}
</style>
