<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { createEventDispatcher, onDestroy, onMount, getContext, tick } from 'svelte';
	import { v4 as uuidv4 } from 'uuid';
	import { getBackendConfig, getModels as _getModels } from '$lib/apis';
	import { catalogLogoImage } from '$lib/utils';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';

	const dispatch = createEventDispatcher();
	const i18n = getContext<Writable<i18nType>>('i18n');

	import { config, models, settings, user, machines, socket, tools } from '$lib/stores';
	import { getTools } from '$lib/apis/tools';
	import { getMachines, templatesApi } from '$lib/apis/machines';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import {
		applyBotGatewayRebalance,
		beginBotGatewayLogin,
		blockAdminBotGatewayBinding,
		discoverBotGatewayGroups,
		getAdminBotGatewayBindings,
		getBotGatewayConnections,
		getBotGatewayGroups,
		getBotGatewayLoginState,
		getBotGatewayAdminSettings,
		getBotGatewayOperationsOverview,
		logoutBotGateway,
		previewBotGatewayRebalance,
		reconnectBotGateway,
		resetBotGatewayCircuit,
		setQQBotCredentials,
		setBotGatewayNodeDraining,
		unblockAdminBotGatewayBinding,
		updateBotGatewayConnection,
		updateBotGatewayAdminSettings,
		updateBotGatewayGroup,
		type BotGatewayBinding,
		type BotGatewayChannel,
		type BotGatewayConnection,
		type BotGatewayGroup,
		type BotGatewayLoginSession,
		type BotGatewayAdminSettings,
		type BotGatewayOperationsOverview,
		type BotGatewayRebalancePlan
	} from '$lib/apis/bot-gateway';

	import Switch from '$lib/components/common/Switch.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Cog6 from '$lib/components/icons/Cog6.svelte';
	import Cloud from '$lib/components/icons/Cloud.svelte';
	import Connection from '$lib/components/chat/Settings/Tools/Connection.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';

	import AddToolServerModal from '$lib/components/AddToolServerModal.svelte';
	import CatalogModal from '$lib/components/common/CatalogModal.svelte';
	import GlobeAlt from '$lib/components/icons/GlobeAlt.svelte';
	import Server from '$lib/components/icons/Server.svelte';
	import CodeBracket from '$lib/components/icons/CodeBracket.svelte';
	import AddMachineModal from '$lib/components/AddMachineModal.svelte';
	import UserMachinesModal from '$lib/components/chat/UserMachinesModal.svelte';
	import Apps from './Apps.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import QRCode from '$lib/components/common/QRCode.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import ExternalKnowledge from './ExternalKnowledge.svelte';

	import {
		getToolServerConnections,
		setToolServerConnections,
		getMachineConnections,
		setMachineConnections,
		getConnectorsCatalog,
		getConnectorAuth
	} from '$lib/apis/configs';

	export let saveSettings: Function;
	/** Opened from the chat's machine menu: start Add Machine on this type ('local' or 'url'). */
	export let addMachine = '';

	type ToolServerConnection = any;
	type MachineConnection = {
		id?: string;
		url?: string;
		name?: string;
		key?: string;
		enabled?: boolean;
		[key: string]: any;
	};

	const botChannels: { channel: BotGatewayChannel; title: string; description: string }[] = [
		{
			channel: 'wechat',
			title: 'WeChat',
			description: 'Forward personal WeChat messages into the Ryan AI conversation pipeline.'
		},
		{
			channel: 'qq',
			title: 'QQ',
			description: 'Forward personal QQ messages into the Ryan AI conversation pipeline.'
		}
	];

	const inputClass =
		'h-7 w-full rounded-lg border border-gray-100/50 bg-gray-50/40 px-2 text-xs text-gray-700 outline-hidden transition-colors placeholder:text-gray-300 focus:border-blue-400 dark:border-white/[0.04] dark:bg-white/[0.03] dark:text-gray-300 dark:placeholder:text-gray-700 dark:focus:border-blue-500';
	const secondaryButtonClass =
		'rounded-lg border border-gray-200/70 px-2.5 py-1.5 text-xs text-gray-600 transition hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40 dark:border-white/10 dark:text-gray-300 dark:hover:bg-white/5';

	let servers: ToolServerConnection[] | null = null;
	let showConnectionModal = false;
	let addOpenAPIConnection = false;
	let showConnectorCatalogModal = false;
	// A connector picked in Search connectors, opened in Add Connection with its URL, name and auth type filled in.
	let catalogConnector: any = null;

	// GitHub-style servers declare the Authorization header they want; for the rest, ask the server itself.
	const selectConnector = async (connector: any) => {
		const wantsKey = (connector.headers ?? []).some(
			(header: string) => header.toLowerCase() === 'authorization'
		);
		const detected = wantsKey
			? null
			: await getConnectorAuth(localStorage.token, connector.url).catch(() => null);
		catalogConnector = {
			type: connector.type,
			url: connector.url,
			auth_type: detected?.auth_type ?? 'bearer',
			key: '',
			info: {
				id: connector.id,
				name: connector.name,
				description: connector.description,
				...(connector.logo_url
					? { profile_image_url: await catalogLogoImage(connector.logo_url) }
					: {})
			},
			config: { enable: true }
		};
		addOpenAPIConnection = false;
		showConnectionModal = true;
	};

	// Machine admin connections
	let machineConnections: MachineConnection[] | null = null;
	let showAddMachineModal = false;
	let editMachineIdx: number | null = null;
	let addMachineTarget: 'url' | 'local' = 'url';
	$: if (!showAddMachineModal) addMachineTarget = 'url';

	// Terminals connections and their machines: the same dialog the machine menu opens.
	let writable: { id: string; name: string }[] = [];
	$: if ($machines)
		templatesApi('/connections')
			.then((rows) => (writable = rows))
			.catch(() => (writable = []));
	let showMachine = false;
	let machineId: string | null = null;
	let machineConnection: { id: string; name: string } | null = null;
	const openMachine = (connection: { id: string; name: string }, id: string | null = null) => {
		machineConnection = connection;
		machineId = id;
		showMachine = true;
	};
	const machinesOf = (items: any[] | null, connectionId: string) =>
		(items ?? []).filter(
			(m) => m.template_id && m.id.slice(0, m.id.lastIndexOf(':')) === `template:${connectionId}`
		);

	// Every section loads in parallel behind one spinner.
	let connectionsLoaded = false;
	let knowledgeLoaded = false;
	let appsLoaded = false;

	$: loaded =
		connectionsLoaded && knowledgeLoaded && (appsLoaded || !$config?.features?.enable_apps);

	let botConnections: BotGatewayConnection[] | null = null;
	let botLoadError = false;
	let botConnectionsLoading = false;
	let botBusy: Record<string, boolean> = {};
	let userBotQuery = '';
	let adminBindings: BotGatewayBinding[] | null = null;
	let adminBindingsLoading = false;
	let adminBindingsLoadError = false;
	let bindingQuery = '';
	let bindingAction: { binding: BotGatewayBinding; action: 'block' | 'unblock' } | null = null;
	let showBindingActionConfirm = false;

	let showQQCredentialsModal = false;
	let qqAppId = '';
	let qqAppSecret = '';
	let qqCredentialsConnectionId: string | null = null;

	let showLoginModal = false;
	let loginChannel: BotGatewayChannel = 'wechat';
	let loginSession: BotGatewayLoginSession | null = null;
	let loginLoading = false;
	let loginPoll: ReturnType<typeof setInterval> | null = null;
	let loginPollInFlight = false;
	let loginGeneration = 0;
	let loginConnectionId: string | null = null;

	let showGroupsModal = false;
	let groupsConnection: BotGatewayConnection | null = null;
	let botGroups: BotGatewayGroup[] | null = null;
	let groupQuery = '';
	let groupsLoading = false;

	let showLogoutConfirm = false;
	let logoutConnection: BotGatewayConnection | null = null;
	let userBotSettings: BotGatewayAdminSettings | null = null;
	let botPolicyBusy = false;
	let operations: BotGatewayOperationsOverview | null = null;
	let operationsPoll: ReturnType<typeof setInterval> | null = null;
	let operationsLoading = false;
	let operationsBusy = false;
	let rebalancePreview: BotGatewayRebalancePlan | null = null;
	let showRebalanceConfirm = false;

	$: filteredGroups = (botGroups ?? []).filter((group) =>
		`${group.name} ${group.id}`.toLocaleLowerCase().includes(groupQuery.trim().toLocaleLowerCase())
	);
	$: filteredBindings = (adminBindings ?? []).filter((binding) =>
		`${binding.display_name ?? ''} ${binding.user_name ?? ''} ${binding.user_username ?? ''} ${binding.user_email ?? ''} ${binding.external_user_id} ${binding.user_id} ${binding.channel}`
			.toLocaleLowerCase()
			.includes(bindingQuery.trim().toLocaleLowerCase())
	);
	$: userBotConnections = (botConnections ?? []).filter(
		(connection) => connection.owner_user_id && connection.credentials_configured
	);
	$: filteredUserBotConnections = userBotConnections.filter((connection) =>
		`${connection.owner_name ?? ''} ${connection.owner_username ?? ''} ${connection.owner_email ?? ''} ${connection.owner_user_id ?? ''} ${connection.account_name ?? ''} ${connection.account_id ?? ''} ${connection.channel}`
			.toLocaleLowerCase()
			.includes(userBotQuery.trim().toLocaleLowerCase())
	);
	$: if (!showLoginModal && (loginPoll || loginSession || loginLoading || loginConnectionId)) {
		resetLoginState();
	}
	$: if (!showQQCredentialsModal && (qqAppId || qqAppSecret || qqCredentialsConnectionId)) {
		clearQQCredentials();
	}

	const getConnection = (channel: BotGatewayChannel) =>
		botConnections?.find((connection) => connection.channel === channel) ?? null;

	const channelTitle = (channel: BotGatewayChannel) =>
		$i18n.t(channel === 'wechat' ? 'WeChat' : 'QQ');
	const coordinationModeLabel = (mode?: string) =>
		$i18n.t(mode === 'redis' ? 'Redis coordination mode' : 'Single-node mode');
	const schedulerModeLabel = (mode?: string) =>
		$i18n.t(
			(
				{
					static: 'Static mode',
					shadow: 'Preview mode',
					auto: 'Automatic mode'
				} as Record<string, string>
			)[mode ?? ''] ?? 'Static mode'
		);
	const circuitStateLabel = (state?: string) =>
		$i18n.t(
			(
				{
					closed: 'Circuit closed',
					open: 'Circuit open',
					half_open: 'Circuit half-open'
				} as Record<string, string>
			)[state ?? ''] ?? '—'
		);
	const loginSucceeded = (state?: string) =>
		['connected', 'confirmed', 'success'].includes(state ?? '');
	const loginFinished = (state?: string) =>
		loginSucceeded(state) ||
		['expired', 'error', 'failed', 'cancelled', 'logged_out', 'degraded', 'unavailable'].includes(
			state ?? ''
		);

	const statusLabel = (status?: string) => {
		switch (status) {
			case 'connected':
				return $i18n.t('Connected');
			case 'connecting':
			case 'pending':
			case 'awaiting_scan':
				return $i18n.t('Connecting');
			case 'error':
				return $i18n.t('Error');
			default:
				return $i18n.t('Disconnected');
		}
	};

	const statusClass = (status?: string) => {
		switch (status) {
			case 'connected':
				return 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300';
			case 'connecting':
			case 'pending':
				return 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300';
			case 'error':
				return 'bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300';
			default:
				return 'bg-gray-100 text-gray-500 dark:bg-white/5 dark:text-gray-400';
		}
	};

	const setBusy = (key: string, value: boolean) => {
		botBusy = { ...botBusy, [key]: value };
	};

	const loadBotConnections = async (notify = false) => {
		if (botConnectionsLoading) return;
		botConnectionsLoading = true;
		try {
			botConnections = await getBotGatewayConnections(localStorage.token);
			botLoadError = false;
		} catch (error) {
			botConnections = [];
			botLoadError = true;
			if (notify) toast.error($i18n.t('Failed to load messaging bot connections.'));
		} finally {
			botConnectionsLoading = false;
		}
	};

	const loadAdminBindings = async (notify = false) => {
		if (adminBindingsLoading) return;
		adminBindingsLoading = true;
		try {
			adminBindings = await getAdminBotGatewayBindings(localStorage.token);
			adminBindingsLoadError = false;
		} catch (error) {
			adminBindings ??= [];
			adminBindingsLoadError = true;
			if (notify) {
				toast.error(
					error instanceof Error ? error.message : $i18n.t('Failed to load bot bindings.')
				);
			}
		} finally {
			adminBindingsLoading = false;
		}
	};

	const loadUserBotPolicy = async () => {
		try {
			userBotSettings = await getBotGatewayAdminSettings(localStorage.token);
		} catch (error) {
			if (botLoadError) return;
			toast.error(error instanceof Error ? error.message : $i18n.t('Failed to load bot policy.'));
		}
	};

	const loadOperations = async (notify = false) => {
		if (operationsLoading) return;
		operationsLoading = true;
		try {
			operations = await getBotGatewayOperationsOverview(localStorage.token);
		} catch (error) {
			if (notify)
				toast.error(
					error instanceof Error ? error.message : $i18n.t('Failed to load bot runtime status.')
				);
		} finally {
			operationsLoading = false;
		}
	};

	const setNodeDraining = async (nodeId: string, draining: boolean) => {
		if (operationsBusy) return;
		operationsBusy = true;
		try {
			await setBotGatewayNodeDraining(localStorage.token, nodeId, draining);
			await loadOperations();
			toast.success(
				draining ? $i18n.t('Gateway node is draining.') : $i18n.t('Gateway node resumed.')
			);
		} catch (error) {
			toast.error(
				error instanceof Error ? error.message : $i18n.t('Failed to update gateway node.')
			);
		} finally {
			operationsBusy = false;
		}
	};

	const resetShardCircuit = async (shardId: string) => {
		const connection = operations?.connections.find((item) => item.shard_id === shardId);
		if (!connection || operationsBusy) return;
		operationsBusy = true;
		try {
			await resetBotGatewayCircuit(localStorage.token, connection.id);
			await loadOperations();
			toast.success($i18n.t('Shard circuit reset.'));
		} catch (error) {
			toast.error(
				error instanceof Error ? error.message : $i18n.t('Failed to reset shard circuit.')
			);
		} finally {
			operationsBusy = false;
		}
	};

	const previewRebalance = async () => {
		if (operationsBusy) return;
		operationsBusy = true;
		try {
			rebalancePreview = await previewBotGatewayRebalance(localStorage.token);
			showRebalanceConfirm =
				rebalancePreview.mode === 'auto' && rebalancePreview.plan.moves.length > 0;
			if (rebalancePreview.mode !== 'auto') {
				toast.success($i18n.t('Rebalance preview updated. Automatic moves are disabled.'));
			} else if (rebalancePreview.plan.moves.length === 0) {
				toast.success($i18n.t('The current assignments are already balanced.'));
			}
		} catch (error) {
			toast.error(error instanceof Error ? error.message : $i18n.t('Failed to preview rebalance.'));
		} finally {
			operationsBusy = false;
		}
	};

	const applyRebalance = async () => {
		if (!rebalancePreview || operationsBusy) return;
		operationsBusy = true;
		try {
			await applyBotGatewayRebalance(localStorage.token, rebalancePreview.plan.moves.slice(0, 1));
			rebalancePreview = null;
			await Promise.all([loadOperations(), loadBotConnections()]);
			toast.success($i18n.t('Rebalance applied.'));
		} catch (error) {
			toast.error(error instanceof Error ? error.message : $i18n.t('Failed to apply rebalance.'));
		} finally {
			operationsBusy = false;
		}
	};

	const updateUserBotPolicy = async (patch: Partial<BotGatewayAdminSettings>) => {
		if (!userBotSettings || botPolicyBusy) return;
		botPolicyBusy = true;
		try {
			userBotSettings = await updateBotGatewayAdminSettings(localStorage.token, patch);
			toast.success($i18n.t('Bot policy saved.'));
		} catch (error) {
			toast.error(error instanceof Error ? error.message : $i18n.t('Failed to save bot policy.'));
		} finally {
			botPolicyBusy = false;
		}
	};

	const toggleBotConnection = async (connection: BotGatewayConnection, enabled: boolean) => {
		const key = `toggle:${connection.channel}`;
		if (botBusy[key]) return;
		setBusy(key, true);
		try {
			await updateBotGatewayConnection(localStorage.token, connection.id, { enabled });
			await loadBotConnections();
			toast.success(enabled ? $i18n.t('Bot enabled.') : $i18n.t('Bot disabled.'));
		} catch (error) {
			toast.error(error instanceof Error ? error.message : $i18n.t('Failed to update bot.'));
		} finally {
			setBusy(key, false);
		}
	};

	function clearQQCredentials() {
		qqAppId = '';
		qqAppSecret = '';
		qqCredentialsConnectionId = null;
	}

	const openQQCredentials = (connection: BotGatewayConnection) => {
		clearQQCredentials();
		qqCredentialsConnectionId = connection.id;
		showQQCredentialsModal = true;
	};

	const saveQQCredentials = async () => {
		if (!qqCredentialsConnectionId || !qqAppId.trim() || !qqAppSecret) return;
		const connectionId = qqCredentialsConnectionId;

		setBusy('qq:credentials', true);
		try {
			await setQQBotCredentials(localStorage.token, connectionId, {
				app_id: qqAppId.trim(),
				app_secret: qqAppSecret
			});
			showQQCredentialsModal = false;
			clearQQCredentials();
			await loadBotConnections();
			toast.success($i18n.t('QQ credentials saved. The secret will not be shown again.'));
		} catch (error) {
			toast.error(
				error instanceof Error ? error.message : $i18n.t('Failed to save QQ credentials.')
			);
		} finally {
			qqAppSecret = '';
			setBusy('qq:credentials', false);
		}
	};

	function stopLoginPolling() {
		if (loginPoll) {
			clearInterval(loginPoll);
			loginPoll = null;
		}
	}

	function resetLoginState() {
		loginGeneration += 1;
		stopLoginPolling();
		loginPollInFlight = false;
		loginConnectionId = null;
		loginSession = null;
		loginLoading = false;
	}

	const pollLoginState = async () => {
		if (loginPollInFlight || !showLoginModal || !loginConnectionId) return;
		const generation = loginGeneration;
		const connectionId = loginConnectionId;
		loginPollInFlight = true;
		try {
			const session = await getBotGatewayLoginState(localStorage.token, connectionId);
			if (generation !== loginGeneration || !showLoginModal) return;
			loginSession = session;
			if (loginSucceeded(session.state)) {
				stopLoginPolling();
				await loadBotConnections();
				toast.success(
					$i18n.t('{{channel}} bot connected.', { channel: channelTitle(loginChannel) })
				);
			} else if (loginFinished(session.state)) {
				stopLoginPolling();
			}
		} catch {
			// A temporary polling failure should not discard the QR code already shown.
		} finally {
			if (generation === loginGeneration) loginPollInFlight = false;
		}
	};

	const openLogin = async (connection: BotGatewayConnection) => {
		resetLoginState();
		const generation = loginGeneration;
		loginChannel = connection.channel;
		loginConnectionId = connection.id;
		loginLoading = true;
		showLoginModal = true;
		// Poll immediately because the sidecar can expose the QR code before
		// the initial login request returns to the browser.
		loginPoll = setInterval(pollLoginState, 1000);
		try {
			const session = await beginBotGatewayLogin(localStorage.token, connection.id);
			if (generation !== loginGeneration || !showLoginModal) return;
			loginSession = session;
			if (loginSucceeded(session.state)) {
				stopLoginPolling();
				await loadBotConnections();
				toast.success(
					$i18n.t('{{channel}} bot connected.', { channel: channelTitle(connection.channel) })
				);
			} else if (loginFinished(session.state)) {
				stopLoginPolling();
			}
		} catch (error) {
			if (generation === loginGeneration) {
				if (!loginSession?.qr_code) {
					showLoginModal = false;
					stopLoginPolling();
					toast.error(
						error instanceof Error ? error.message : $i18n.t('Failed to start QR login.')
					);
				}
			}
		} finally {
			if (generation === loginGeneration) loginLoading = false;
		}
	};

	const reconnect = async (connection: BotGatewayConnection) => {
		const key = `reconnect:${connection.channel}`;
		setBusy(key, true);
		try {
			await reconnectBotGateway(localStorage.token, connection.id);
			await loadBotConnections();
			toast.success($i18n.t('Reconnect requested.'));
		} catch (error) {
			toast.error(error instanceof Error ? error.message : $i18n.t('Failed to reconnect bot.'));
		} finally {
			setBusy(key, false);
		}
	};

	const requestLogout = (connection: BotGatewayConnection) => {
		logoutConnection = connection;
		showLogoutConfirm = true;
	};

	const confirmLogout = async () => {
		if (!logoutConnection) return;
		const connection = logoutConnection;
		setBusy(`logout:${connection.channel}`, true);
		try {
			await logoutBotGateway(localStorage.token, connection.id);
			await loadBotConnections();
			toast.success($i18n.t('Bot logged out.'));
		} catch (error) {
			toast.error(error instanceof Error ? error.message : $i18n.t('Failed to log out bot.'));
		} finally {
			logoutConnection = null;
			setBusy(`logout:${connection.channel}`, false);
		}
	};

	const loadGroups = async (connection: BotGatewayConnection) => {
		groupsLoading = true;
		try {
			botGroups = await getBotGatewayGroups(localStorage.token, connection.id);
		} catch (error) {
			botGroups = [];
			toast.error(error instanceof Error ? error.message : $i18n.t('Failed to load groups.'));
		} finally {
			groupsLoading = false;
		}
	};

	const openGroups = async (connection: BotGatewayConnection) => {
		groupsConnection = connection;
		groupQuery = '';
		botGroups = null;
		showGroupsModal = true;
		await loadGroups(connection);
	};

	const discoverGroups = async () => {
		if (!groupsConnection) return;
		groupsLoading = true;
		try {
			botGroups = await discoverBotGatewayGroups(localStorage.token, groupsConnection.id);
			toast.success($i18n.t('Group discovery refreshed.'));
		} catch (error) {
			toast.error(error instanceof Error ? error.message : $i18n.t('Failed to discover groups.'));
		} finally {
			groupsLoading = false;
		}
	};

	const toggleGroup = async (group: BotGatewayGroup, allowed: boolean) => {
		if (!groupsConnection) return;
		const key = `group:${group.id}`;
		setBusy(key, true);
		try {
			const updated = await updateBotGatewayGroup(
				localStorage.token,
				groupsConnection.id,
				group.id,
				{ allowed }
			);
			botGroups = (botGroups ?? []).map((item) => (item.id === group.id ? updated : item));
		} catch (error) {
			toast.error(error instanceof Error ? error.message : $i18n.t('Failed to update group.'));
		} finally {
			setBusy(key, false);
		}
	};

	const requestBindingAction = (binding: BotGatewayBinding, action: 'block' | 'unblock') => {
		bindingAction = { binding, action };
		showBindingActionConfirm = true;
	};

	const confirmBindingAction = async () => {
		if (!bindingAction) return;
		const { binding, action } = bindingAction;
		const key = `binding:${binding.id}`;
		setBusy(key, true);
		try {
			if (action === 'block') {
				await blockAdminBotGatewayBinding(localStorage.token, binding.id);
				toast.success($i18n.t('Messaging identity blocked.'));
			} else {
				await unblockAdminBotGatewayBinding(localStorage.token, binding.id);
				toast.success($i18n.t('Messaging identity unblocked. The user must bind it again.'));
			}
			await loadAdminBindings();
		} catch (error) {
			toast.error(
				error instanceof Error ? error.message : $i18n.t('Failed to update bot binding.')
			);
		} finally {
			bindingAction = null;
			setBusy(key, false);
		}
	};
	const addConnectionHandler = async (server: ToolServerConnection) => {
		servers = [...(servers ?? []), server];
		await updateHandler();
	};

	const updateHandler = async () => {
		const res = await setToolServerConnections(localStorage.token, {
			TOOL_SERVER_CONNECTIONS: servers
		}).catch(() => {
			toast.error($i18n.t('Failed to save connections'));
			return null;
		});

		if (res) {
			toast.success($i18n.t('Connections saved successfully'));
			tools.set(await getTools(localStorage.token));
		}
	};

	const saveMachines = async () => {
		const res = await setMachineConnections(localStorage.token, {
			MACHINE_CONNECTIONS: machineConnections
		}).catch((err) => {
			toast.error($i18n.t('Failed to save machines'));
			return null;
		});

		if (res) {
			toast.success($i18n.t('Machines saved'));
			await config.set(await getBackendConfig());

			// Refresh the machines store so changes are reflected immediately
			const systemMachines = await getMachines(localStorage.token);
			const systemEntries = systemMachines.map((t) => ({
				...t,
				url: `${WEBUI_API_BASE_URL}/machines/${t.id}`,
				name: t.name,
				key: localStorage.token,
				config: t.config ?? {}
			}));
			machines.set(systemEntries as any);
		}
	};

	const addMachineConnection = async (server: MachineConnection) => {
		if (/^(ssh|local):\/\//.test(String(server.url ?? ''))) {
			// Installed over SSH or on this computer: the backend already saved the machine.
			// Reload the list, then apply the rest of the form (name, access, options) to it.
			const res = await getMachineConnections(localStorage.token).catch(() => null);
			machineConnections = (res?.MACHINE_CONNECTIONS ?? machineConnections) as MachineConnection[];
			machineConnections = (machineConnections ?? []).map((c) =>
				c.id === server.id
					? {
							...c,
							...server,
							name: server.name || c.name, // an empty Name keeps the default the backend picked
							url: c.url,
							key: c.key,
							ssh: c.ssh,
							local: c.local
						}
					: c
			);
			await saveMachines();
			return;
		}
		machineConnections = [...(machineConnections ?? []), { ...server, id: server.id ?? uuidv4() }];
		saveMachines();
	};

	const updateMachineConnection = (idx: number, updated: MachineConnection) => {
		machineConnections = (machineConnections ?? []).map((c, i) =>
			i === idx ? { ...c, ...updated, id: updated.id ?? c.id } : c
		);
		saveMachines();
	};

	const removeMachineConnection = (idx: number) => {
		machineConnections = (machineConnections ?? []).filter((_, i) => i !== idx);
		saveMachines();
	};

	onMount(async () => {
		$socket?.on('events', machinesChanged);
		void Promise.all([
			loadBotConnections(),
			loadAdminBindings(),
			loadUserBotPolicy(),
			loadOperations()
		]);
		operationsPoll = setInterval(() => {
			void loadOperations();
			void loadBotConnections();
		}, 5_000);

		const [serverRes, machineRes] = await Promise.all([
			getToolServerConnections(localStorage.token).catch(() => null),
			getMachineConnections(localStorage.token).catch(() => null)
		]);

		// A list that failed to load stays null, so saving can't overwrite what is stored.
		if (serverRes) {
			servers = (serverRes.TOOL_SERVER_CONNECTIONS ?? []) as ToolServerConnection[];
		} else {
			toast.error($i18n.t('Failed to load connections'));
		}
		if (machineRes) {
			machineConnections = (machineRes.MACHINE_CONNECTIONS ?? []) as MachineConnection[];
		} else {
			toast.error($i18n.t('Failed to load machines'));
		}
		connectionsLoaded = true;
		if (machineConnections && (addMachine === 'local' || addMachine === 'url')) {
			addMachineTarget = addMachine;
			showAddMachineModal = true;
		}
	});

	// An SSH install or upgrade finished (here or in another tab): show the machine's new state.
	const machinesChanged = async (event: { data?: { type?: string } }) => {
		if (event?.data?.type !== 'machines:changed') return;
		const res = await getMachineConnections(localStorage.token).catch(() => null);
		if (res?.MACHINE_CONNECTIONS) {
			machineConnections = res.MACHINE_CONNECTIONS as MachineConnection[];
		}
	};

	onDestroy(() => {
		$socket?.off('events', machinesChanged);
		resetLoginState();
		clearQQCredentials();
		if (operationsPoll) clearInterval(operationsPoll);
	});
</script>

<AddToolServerModal
	openapi={addOpenAPIConnection}
	connection={catalogConnector}
	bind:show={showConnectionModal}
	onSubmit={addConnectionHandler}
/>

<CatalogModal
	bind:show={showConnectorCatalogModal}
	title={$i18n.t('settings.admin.integrations.searchConnectors.label')}
	emptyText={$i18n.t('No connectors found')}
	load={async () => (await getConnectorsCatalog(localStorage.token)).connectors}
	subtitle={(connector) => connector.description}
	tooltip={(connector) => connector.url}
	onSelect={selectConnector}
/>

<AddMachineModal
	bind:show={showAddMachineModal}
	edit={editMachineIdx !== null}
	connection={editMachineIdx !== null ? (machineConnections?.[editMachineIdx] ?? null) : null}
	allowLocal={!(machineConnections ?? []).some((c) => c.local)}
	initialTarget={addMachineTarget}
	onSubmit={(c: MachineConnection) => {
		if (editMachineIdx !== null) {
			updateMachineConnection(editMachineIdx, c);
			editMachineIdx = null;
		} else {
			addMachineConnection(c);
		}
	}}
	onDelete={() => {
		if (editMachineIdx !== null) {
			removeMachineConnection(editMachineIdx);
			editMachineIdx = null;
		}
	}}
/>

<Modal bind:show={showQQCredentialsModal} size="sm">
	<form class="flex flex-col gap-4 p-5" on:submit|preventDefault={saveQQCredentials}>
		<div>
			<h3 class="text-base font-medium text-gray-900 dark:text-white">
				{$i18n.t('Configure QQ bot')}
			</h3>
			<p class="mt-1 text-xs text-gray-500 dark:text-gray-400">
				{$i18n.t(
					'AppSecret is submitted once over the authenticated API and is never loaded back into this page.'
				)}
			</p>
		</div>

		<label class="flex flex-col gap-1.5 text-xs text-gray-600 dark:text-gray-300">
			<span>{$i18n.t('AppID')}</span>
			<input
				class={inputClass}
				type="text"
				name="qq-app-id"
				autocomplete="off"
				bind:value={qqAppId}
				placeholder={$i18n.t('Enter QQ Bot AppID')}
				required
			/>
		</label>

		<label class="flex flex-col gap-1.5 text-xs text-gray-600 dark:text-gray-300">
			<span>{$i18n.t('AppSecret')}</span>
			<SensitiveInput
				variant="settings"
				type="password"
				name="qq-app-secret"
				autocomplete="new-password"
				bind:value={qqAppSecret}
				placeholder={$i18n.t('Enter QQ Bot AppSecret')}
			/>
		</label>

		<div class="flex justify-end gap-2 pt-1">
			<button
				type="button"
				class={secondaryButtonClass}
				on:click={() => {
					showQQCredentialsModal = false;
					clearQQCredentials();
				}}
			>
				{$i18n.t('Cancel')}
			</button>
			<button
				type="submit"
				disabled={!qqAppId.trim() || !qqAppSecret || botBusy['qq:credentials']}
				class="rounded-full bg-gray-900 px-3.5 py-1.5 text-xs text-white transition hover:bg-black disabled:cursor-not-allowed disabled:opacity-40 dark:bg-white dark:text-black dark:hover:bg-gray-100"
			>
				{botBusy['qq:credentials'] ? $i18n.t('Saving…') : $i18n.t('Submit once')}
			</button>
		</div>
	</form>
</Modal>

<Modal bind:show={showLoginModal} size="sm">
	<div class="flex flex-col items-center gap-4 p-5 text-center">
		<div class="w-full text-left">
			<h3 class="text-base font-medium text-gray-900 dark:text-white">
				{$i18n.t('{{channel}} QR login', { channel: channelTitle(loginChannel) })}
			</h3>
			<p class="mt-1 text-xs text-gray-500 dark:text-gray-400">
				{$i18n.t('Scan with the matching personal account to connect this message gateway.')}
			</p>
		</div>

		{#if loginLoading}
			<div class="flex h-56 items-center justify-center">
				<Spinner className="size-6" />
			</div>
		{:else if loginSucceeded(loginSession?.state)}
			<div
				class="flex h-40 w-full items-center justify-center rounded-2xl bg-emerald-50 text-sm text-emerald-700 dark:bg-emerald-950/30 dark:text-emerald-300"
			>
				{$i18n.t('Connected successfully.')}
			</div>
		{:else if loginSession?.qr_code}
			<div
				class="size-56 rounded-2xl border border-gray-100 bg-white p-3 shadow-sm dark:border-white/10"
			>
				<QRCode
					value={loginSession.qr_code}
					alt={$i18n.t('{{channel}} login QR code', { channel: channelTitle(loginChannel) })}
					size={208}
				/>
			</div>
		{:else}
			<div
				class="flex h-40 w-full items-center justify-center rounded-2xl bg-gray-50 px-6 text-sm text-gray-500 dark:bg-white/[0.03] dark:text-gray-400"
			>
				{loginSession?.message || $i18n.t('No QR code is available. Refresh to try again.')}
			</div>
		{/if}

		<div class="text-xs text-gray-500 dark:text-gray-400">
			{statusLabel(loginSession?.state)}
			{#if loginSession?.message}
				<span class="ml-1">· {loginSession.message}</span>
			{/if}
		</div>

		<div class="flex w-full justify-end gap-2">
			<button type="button" class={secondaryButtonClass} on:click={() => (showLoginModal = false)}>
				{$i18n.t('Close')}
			</button>
			<button
				type="button"
				class={secondaryButtonClass}
				disabled={loginLoading || !loginConnectionId}
				on:click={() => {
					const connection = botConnections?.find((item) => item.id === loginConnectionId);
					if (connection) openLogin(connection);
				}}
			>
				{$i18n.t('Refresh QR code')}
			</button>
		</div>
	</div>
</Modal>

<Modal bind:show={showGroupsModal} size="md">
	<div class="flex max-h-[75vh] flex-col p-5">
		<div class="flex items-start justify-between gap-4">
			<div>
				<h3 class="text-base font-medium text-gray-900 dark:text-white">
					{$i18n.t('{{channel}} group allowlist', {
						channel: channelTitle(groupsConnection?.channel ?? 'wechat')
					})}
				</h3>
				<p class="mt-1 text-xs text-gray-500 dark:text-gray-400">
					{$i18n.t('Only allowlisted groups can invoke Ryan AI by mentioning the bot.')}
				</p>
			</div>
			<button
				type="button"
				class={secondaryButtonClass}
				disabled={groupsLoading}
				on:click={discoverGroups}
			>
				{groupsLoading ? $i18n.t('Refreshing…') : $i18n.t('Discover groups')}
			</button>
		</div>

		<input
			class="mt-4 {inputClass}"
			type="search"
			bind:value={groupQuery}
			placeholder={$i18n.t('Search discovered groups')}
			aria-label={$i18n.t('Search discovered groups')}
		/>

		<div class="mt-3 min-h-32 flex-1 overflow-y-auto scrollbar-hover">
			{#if botGroups === null || groupsLoading}
				<div class="flex h-32 items-center justify-center">
					<Spinner className="size-5" />
				</div>
			{:else if filteredGroups.length > 0}
				<div class="flex flex-col divide-y divide-gray-100 dark:divide-white/5">
					{#each filteredGroups as group (group.id)}
						<div
							class="flex items-center justify-between gap-4 py-2.5 {botBusy[`group:${group.id}`]
								? 'opacity-50'
								: ''}"
						>
							<div class="min-w-0">
								<div class="truncate text-xs text-gray-700 dark:text-gray-300">{group.name}</div>
								<div class="truncate font-mono text-[0.6875rem] text-gray-400 dark:text-gray-600">
									{group.id}
									{#if group.member_count !== null}
										· {$i18n.t('{{count}} members', { count: group.member_count })}
									{/if}
								</div>
							</div>
							<Switch
								state={group.allowed}
								ariaLabel={$i18n.t('Allow {{group}}', { group: group.name })}
								on:change={(event: CustomEvent<boolean>) => toggleGroup(group, event.detail)}
							/>
						</div>
					{/each}
				</div>
			{:else}
				<div class="flex h-32 items-center justify-center text-xs text-gray-400 dark:text-gray-600">
					{groupQuery
						? $i18n.t('No groups match your search.')
						: $i18n.t('No groups discovered yet.')}
				</div>
			{/if}
		</div>

		<div class="flex justify-end pt-4">
			<button type="button" class={secondaryButtonClass} on:click={() => (showGroupsModal = false)}>
				{$i18n.t('Done')}
			</button>
		</div>
	</div>
</Modal>

<ConfirmDialog
	bind:show={showLogoutConfirm}
	title={$i18n.t('Log out messaging bot?')}
	message={$i18n.t(
		'The saved channel session will be removed and the bot will stop receiving messages.'
	)}
	confirmLabel={$i18n.t('Log out')}
	on:confirm={confirmLogout}
/>

<ConfirmDialog
	bind:show={showBindingActionConfirm}
	title={bindingAction?.action === 'unblock'
		? $i18n.t('Unblock messaging identity?')
		: $i18n.t('Block messaging identity?')}
	message={bindingAction?.action === 'unblock'
		? $i18n.t('The identity may bind again, but its previous binding will not be restored.')
		: $i18n.t(
				'This identity will immediately lose access and cannot bind again until an administrator unblocks it.'
			)}
	confirmLabel={bindingAction?.action === 'unblock' ? $i18n.t('Unblock') : $i18n.t('Block')}
	on:confirm={confirmBindingAction}
/>

<ConfirmDialog
	bind:show={showRebalanceConfirm}
	title={$i18n.t('Apply bot shard rebalance?')}
	message={$i18n.t(
		'One bot connection will move now. Remaining moves stay pending for later runs.'
	)}
	confirmLabel={$i18n.t('Apply rebalance')}
	on:confirm={applyRebalance}
/>
{#if showMachine && machineConnection}
	<UserMachinesModal bind:show={showMachine} {machineId} connections={[machineConnection]} />
{/if}

<form
	class="flex h-full flex-col justify-between text-sm"
	on:submit|preventDefault={() => {
		updateHandler();
	}}
>
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		{#if !loaded}
			<div class="flex h-full justify-center">
				<div class="my-auto">
					<Spinner className="size-5" />
				</div>
			</div>
		{/if}

		<!-- Mounted while hidden so the sections inside can load. -->
		<div class={loaded ? '' : 'hidden'}>
			<AdminSettingSection title={$i18n.t('Messaging bots')} first>
				<div class="flex flex-col gap-2.5">
					<div class="text-[0.6875rem] text-gray-400 dark:text-gray-600">
						{$i18n.t(
							'Configure policy for user-owned personal WeChat and QQ bots. Credentials and sessions belong to each user.'
						)}
					</div>

					{#if userBotSettings}
						<div
							class="rounded-xl border border-gray-100/80 bg-gray-50/30 p-3 dark:border-white/[0.06] dark:bg-white/[0.02]"
						>
							<div class="flex items-center justify-between gap-3">
								<div>
									<div class="text-xs font-medium text-gray-700 dark:text-gray-300">
										{$i18n.t('Enable messaging bots')}
									</div>
									<div class="mt-0.5 text-[0.6875rem] text-gray-400 dark:text-gray-600">
										{$i18n.t('Allow users to connect and use their own bot accounts.')}
									</div>
								</div>
								<Switch
									state={userBotSettings.enabled}
									ariaLabel={$i18n.t('Enable messaging bots')}
									on:change={(event: CustomEvent<boolean>) =>
										updateUserBotPolicy({ enabled: event.detail })}
								/>
							</div>
							<div class="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
								<div
									class="flex items-center justify-between rounded-lg border border-gray-100/70 px-2.5 py-2 dark:border-white/[0.06]"
								>
									<span class="text-xs text-gray-600 dark:text-gray-400">{$i18n.t('QQ')}</span
									><Switch
										state={userBotSettings.qq_enabled}
										ariaLabel={$i18n.t('Enable QQ')}
										on:change={(event: CustomEvent<boolean>) =>
											updateUserBotPolicy({ qq_enabled: event.detail })}
									/>
								</div>
								<div
									class="flex items-center justify-between rounded-lg border border-gray-100/70 px-2.5 py-2 dark:border-white/[0.06]"
								>
									<span class="text-xs text-gray-600 dark:text-gray-400">{$i18n.t('WeChat')}</span
									><Switch
										state={userBotSettings.wechat_enabled}
										ariaLabel={$i18n.t('Enable WeChat')}
										on:change={(event: CustomEvent<boolean>) =>
											updateUserBotPolicy({ wechat_enabled: event.detail })}
									/>
								</div>
							</div>
							<label class="mt-3 block text-xs text-gray-600 dark:text-gray-400"
								>{$i18n.t('Recommended bot model')}
								<select
									class={inputClass}
									value={userBotSettings.recommended_model_id ?? ''}
									on:change={(event) =>
										updateUserBotPolicy({
											recommended_model_id: (event.currentTarget as HTMLSelectElement).value || null
										})}
								>
									<option value="">{$i18n.t('No recommendation')}</option>
									{#each $models ?? [] as model}<option value={model.id}
											>{model.name || model.id}</option
										>{/each}
								</select>
							</label>
						</div>
					{:else if !botLoadError}
						<div class="flex h-16 items-center justify-center"><Spinner className="size-5" /></div>
					{/if}

					<div class="hidden">
						{#if botConnections === null}
							<div class="flex h-24 items-center justify-center">
								<Spinner className="size-5" />
							</div>
						{:else}
							{#if botLoadError}
								<div
									class="flex items-center justify-between gap-3 rounded-xl border border-amber-200/70 bg-amber-50/60 px-3 py-2 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/20 dark:text-amber-300"
								>
									<span>{$i18n.t('Bot Gateway API is unavailable.')}</span>
									<button
										type="button"
										class="underline underline-offset-2"
										on:click={() => loadBotConnections(true)}
									>
										{$i18n.t('Retry')}
									</button>
								</div>
							{/if}

							<div class="grid grid-cols-1 gap-2.5 xl:grid-cols-2">
								{#each botChannels as definition (definition.channel)}
									{@const connection = getConnection(definition.channel)}
									<div
										class="rounded-xl border border-gray-100/80 bg-gray-50/30 p-3 dark:border-white/[0.06] dark:bg-white/[0.02]"
									>
										<div class="flex items-start justify-between gap-3">
											<div class="flex min-w-0 items-center gap-2.5">
												<div
													class="flex size-8 shrink-0 items-center justify-center rounded-xl {definition.channel ===
													'wechat'
														? 'bg-emerald-500 text-white'
														: 'bg-blue-500 text-white'} text-sm font-semibold"
												>
													{definition.channel === 'wechat' ? '微' : 'Q'}
												</div>
												<div class="min-w-0">
													<div class="flex items-center gap-1.5">
														<div
															class="truncate text-xs font-medium text-gray-800 dark:text-gray-200"
														>
															{$i18n.t(definition.title)}
														</div>
														<span
															class="rounded-full px-1.5 py-0.5 text-[0.625rem] {statusClass(
																connection?.status
															)}"
														>
															{statusLabel(connection?.status)}
														</span>
													</div>
													<div class="truncate text-[0.6875rem] text-gray-400 dark:text-gray-600">
														{connection?.account_name ||
															connection?.account_id ||
															$i18n.t('No account connected')}
													</div>
												</div>
											</div>

											{#if connection}
												<div class={botBusy[`toggle:${definition.channel}`] ? 'opacity-50' : ''}>
													<Switch
														state={connection.enabled}
														ariaLabel={$i18n.t('Enable {{channel}} bot', {
															channel: $i18n.t(definition.title)
														})}
														on:change={(event: CustomEvent<boolean>) =>
															toggleBotConnection(connection, event.detail)}
													/>
												</div>
											{/if}
										</div>

										<p
											class="mt-2 text-[0.6875rem] leading-relaxed text-gray-400 dark:text-gray-600"
										>
											{$i18n.t(definition.description)}
										</p>

										{#if definition.channel === 'qq'}
											<div class="mt-2 text-[0.6875rem] text-gray-500 dark:text-gray-500">
												{connection?.credentials_configured
													? $i18n.t('App credentials configured')
													: $i18n.t('App credentials required')}
											</div>
										{/if}

										{#if connection?.last_error}
											<div
												class="mt-2 line-clamp-2 rounded-lg bg-red-50 px-2 py-1.5 text-[0.6875rem] text-red-600 dark:bg-red-950/20 dark:text-red-300"
											>
												{connection.last_error}
											</div>
										{/if}

										<div class="mt-3 flex flex-wrap gap-1.5">
											{#if definition.channel === 'qq'}
												<button
													type="button"
													class={secondaryButtonClass}
													disabled={!connection}
													on:click={() => connection && openQQCredentials(connection)}
												>
													{connection?.credentials_configured
														? $i18n.t('Replace credentials')
														: $i18n.t('Configure credentials')}
												</button>
											{/if}

											<button
												type="button"
												class={secondaryButtonClass}
												disabled={!connection}
												on:click={() => connection && openLogin(connection)}
											>
												{connection?.status === 'connected'
													? $i18n.t('Log in again')
													: $i18n.t('QR login')}
											</button>

											<button
												type="button"
												class={secondaryButtonClass}
												disabled={!connection || botBusy[`reconnect:${definition.channel}`]}
												on:click={() => connection && reconnect(connection)}
											>
												{$i18n.t('Reconnect')}
											</button>

											<button
												type="button"
												class={secondaryButtonClass}
												disabled={!connection}
												on:click={() => connection && openGroups(connection)}
											>
												{$i18n.t('Group allowlist')}
											</button>

											<button
												type="button"
												class="{secondaryButtonClass} hover:border-red-200 hover:text-red-600 dark:hover:border-red-900 dark:hover:text-red-300"
												disabled={!connection || botBusy[`logout:${definition.channel}`]}
												on:click={() => connection && requestLogout(connection)}
											>
												{$i18n.t('Log out')}
											</button>
										</div>
									</div>
								{/each}
							</div>
						{/if}
					</div>

					<div class="mt-1 border-t border-gray-100/80 pt-3 dark:border-white/[0.06]">
						<div class="flex items-center justify-between gap-3">
							<div>
								<div class="text-xs font-medium text-gray-700 dark:text-gray-300">
									{$i18n.t('User bot connections')}
								</div>
								<div class="mt-0.5 text-[0.6875rem] text-gray-400 dark:text-gray-600">
									{$i18n.t(
										'Bot accounts appear here as soon as a user saves credentials or completes login.'
									)}
								</div>
							</div>
							<button
								type="button"
								class={secondaryButtonClass}
								on:click={() => loadBotConnections(true)}
							>
								{$i18n.t('Refresh')}
							</button>
						</div>

						<input
							class="mt-3 {inputClass}"
							type="search"
							bind:value={userBotQuery}
							placeholder={$i18n.t('Search by user or bot account')}
							aria-label={$i18n.t('Search user bot connections')}
						/>

						{#if botConnections === null}
							<div class="flex h-20 items-center justify-center">
								<Spinner className="size-5" />
							</div>
						{:else if filteredUserBotConnections.length > 0}
							<div
								class="mt-2 max-h-56 overflow-y-auto rounded-xl border border-gray-100/80 px-3 scrollbar-hover dark:border-white/[0.06]"
							>
								{#each filteredUserBotConnections as connection (connection.id)}
									<div
										class="flex items-center justify-between gap-3 border-b border-gray-100 py-2.5 last:border-b-0 dark:border-white/[0.05]"
									>
										<div class="min-w-0">
											<div class="truncate text-xs text-gray-700 dark:text-gray-300">
												{connection.owner_name ||
													connection.owner_username ||
													connection.owner_email ||
													connection.owner_user_id}
											</div>
											<div class="truncate text-[0.6875rem] text-gray-400 dark:text-gray-600">
												{#if connection.owner_username || connection.owner_email}
													{connection.owner_username || connection.owner_email} ·
												{/if}
												{channelTitle(connection.channel)} · {connection.account_name ||
													connection.account_id ||
													$i18n.t('Account pending')}
											</div>
										</div>
										<div class="flex shrink-0 items-center gap-1.5">
											<span
												class="rounded-full bg-blue-50 px-1.5 py-0.5 text-[0.625rem] text-blue-700 dark:bg-blue-950/30 dark:text-blue-300"
											>
												{$i18n.t('Bound')}
											</span>
											<span
												class="rounded-full px-1.5 py-0.5 text-[0.625rem] {statusClass(
													connection.status
												)}"
											>
												{statusLabel(connection.status)}
											</span>
										</div>
									</div>
								{/each}
							</div>
						{:else}
							<div class="py-4 text-xs text-gray-400 dark:text-gray-600">
								{userBotQuery
									? $i18n.t('No user bot connections match your search.')
									: $i18n.t('No user bot connections found.')}
							</div>
						{/if}
					</div>

					<div class="mt-1 border-t border-gray-100/80 pt-3 dark:border-white/[0.06]">
						<div class="flex items-center justify-between gap-3">
							<div>
								<div class="text-xs font-medium text-gray-700 dark:text-gray-300">
									{$i18n.t('User bindings')}
								</div>
								<div class="mt-0.5 text-[0.6875rem] text-gray-400 dark:text-gray-600">
									{$i18n.t('Review, block, or unblock external messaging identities.')}
								</div>
							</div>
							<button
								type="button"
								class={secondaryButtonClass}
								disabled={adminBindingsLoading}
								on:click={() => loadAdminBindings(true)}
							>
								{adminBindingsLoading ? $i18n.t('Refreshing…') : $i18n.t('Refresh')}
							</button>
						</div>

						<input
							class="mt-3 {inputClass}"
							type="search"
							bind:value={bindingQuery}
							placeholder={$i18n.t('Search by account or Ryan AI user ID')}
							aria-label={$i18n.t('Search bot bindings')}
						/>

						{#if adminBindingsLoadError}
							<div
								class="mt-2 rounded-lg border border-amber-200/70 bg-amber-50/60 px-3 py-2 text-[0.6875rem] text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/20 dark:text-amber-300"
							>
								{$i18n.t('Bot bindings could not be loaded. Retry when the gateway is enabled.')}
							</div>
						{/if}

						{#if adminBindings === null}
							<div class="flex h-20 items-center justify-center">
								<Spinner className="size-5" />
							</div>
						{:else if filteredBindings.length > 0}
							<div
								class="mt-2 max-h-56 overflow-y-auto rounded-xl border border-gray-100/80 px-3 scrollbar-hover dark:border-white/[0.06]"
							>
								{#each filteredBindings as binding (binding.id)}
									<div
										class="flex items-center justify-between gap-3 border-b border-gray-100 py-2.5 last:border-b-0 dark:border-white/[0.05]"
									>
										<div class="min-w-0">
											<div class="flex items-center gap-1.5">
												<div class="truncate text-xs text-gray-700 dark:text-gray-300">
													{binding.user_name ||
														binding.user_username ||
														binding.user_email ||
														binding.user_id}
												</div>
												<span
													class="rounded-full px-1.5 py-0.5 text-[0.625rem] {binding.blocked
														? 'bg-red-50 text-red-700 dark:bg-red-950/30 dark:text-red-300'
														: binding.enabled
															? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/30 dark:text-emerald-300'
															: 'bg-gray-100 text-gray-500 dark:bg-white/5 dark:text-gray-400'}"
												>
													{binding.blocked
														? $i18n.t('Blocked')
														: binding.enabled
															? $i18n.t('Active')
															: $i18n.t('Inactive')}
												</span>
											</div>
											<div
												class="truncate font-mono text-[0.6875rem] text-gray-400 dark:text-gray-600"
											>
												{#if binding.user_username || binding.user_email}
													{$i18n.t('Ryan AI account')}: {binding.user_username ||
														binding.user_email} · {$i18n.t('Nickname')}: {binding.user_name ||
														'—'}<br />
												{/if}
												{channelTitle(binding.channel)} · {binding.external_user_id} · {$i18n.t(
													'User ID'
												)}: {binding.user_id}
											</div>
										</div>
										<button
											type="button"
											class="shrink-0 text-xs {binding.blocked
												? 'text-blue-600 hover:text-blue-800 dark:text-blue-400 dark:hover:text-blue-300'
												: 'text-gray-500 hover:text-red-600 dark:text-gray-500 dark:hover:text-red-300'}"
											disabled={botBusy[`binding:${binding.id}`]}
											on:click={() =>
												requestBindingAction(binding, binding.blocked ? 'unblock' : 'block')}
										>
											{binding.blocked ? $i18n.t('Unblock') : $i18n.t('Block')}
										</button>
									</div>
								{/each}
							</div>
						{:else}
							<div class="py-4 text-xs text-gray-400 dark:text-gray-600">
								{bindingQuery
									? $i18n.t('No bot bindings match your search.')
									: $i18n.t('No bot bindings found.')}
							</div>
						{/if}
					</div>
				</div>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Bot runtime status')}>
				<div class="flex items-center justify-between gap-3">
					<div class="text-[0.6875rem] text-gray-400 dark:text-gray-600">
						{operations
							? $i18n.t('{{mode}} coordination · updated every 5 seconds', {
									mode: coordinationModeLabel(operations.coordination_mode)
								})
							: $i18n.t('Loading gateway runtime status…')}
					</div>
					<div class="flex gap-1.5">
						<button
							type="button"
							class={secondaryButtonClass}
							disabled={operationsBusy || operationsLoading}
							on:click={previewRebalance}
						>
							{$i18n.t('Preview rebalance')}
						</button>
						<button
							type="button"
							class={secondaryButtonClass}
							disabled={operationsLoading}
							on:click={() => loadOperations(true)}
						>
							{$i18n.t('Refresh')}
						</button>
					</div>
				</div>

				{#if operations === null}
					<div class="flex h-20 items-center justify-center"><Spinner className="size-5" /></div>
				{:else}
					<div class="mt-3 grid grid-cols-1 gap-2 lg:grid-cols-2">
						{#each operations.nodes as node (node.id)}
							<div class="border border-gray-100/80 p-3 dark:border-white/[0.06]">
								<div class="flex items-start justify-between gap-3">
									<div class="min-w-0">
										<div class="truncate font-mono text-xs text-gray-700 dark:text-gray-300">
											{node.id}
										</div>
										<div class="mt-0.5 text-[0.6875rem] text-gray-400 dark:text-gray-600">
											{node.runtime
												? node.runtime.draining
													? $i18n.t('Draining')
													: $i18n.t('Active')
												: $i18n.t('Offline or unreachable')}
											· {node.runtime?.shards.length ?? 0}
											{$i18n.t('shards')}
										</div>
									</div>
									<button
										type="button"
										class={secondaryButtonClass}
										disabled={!node.runtime || operationsBusy}
										on:click={() => setNodeDraining(node.id, !node.runtime?.draining)}
									>
										{node.runtime?.draining ? $i18n.t('Resume') : $i18n.t('Drain')}
									</button>
								</div>
							</div>
						{/each}
					</div>

					<div class="mt-2 overflow-x-auto border border-gray-100/80 dark:border-white/[0.06]">
						<table class="w-full min-w-[42rem] text-left text-[0.6875rem]">
							<thead class="bg-gray-50/60 text-gray-400 dark:bg-white/[0.02] dark:text-gray-600">
								<tr>
									<th class="px-3 py-2 font-medium">{$i18n.t('Shard')}</th>
									<th class="px-3 py-2 font-medium">{$i18n.t('Accounts')}</th>
									<th class="px-3 py-2 font-medium">{$i18n.t('Process')}</th>
									<th class="px-3 py-2 font-medium">{$i18n.t('Epoch')}</th>
									<th class="px-3 py-2 font-medium">{$i18n.t('Restarts')}</th>
									<th class="px-3 py-2 font-medium">{$i18n.t('Circuit')}</th>
									<th class="px-3 py-2 font-medium"
										><span class="sr-only">{$i18n.t('Actions')}</span></th
									>
								</tr>
							</thead>
							<tbody class="divide-y divide-gray-100 dark:divide-white/[0.05]">
								{#each operations.shards as shard (shard.id)}
									<tr>
										<td class="px-3 py-2 font-mono text-gray-700 dark:text-gray-300">{shard.id}</td>
										<td class="px-3 py-2 text-gray-500"
											>{shard.runtime?.member_count ?? 0}/{shard.account_capacity}</td
										>
										<td class="px-3 py-2 text-gray-500"
											>{shard.runtime?.running ? $i18n.t('Running') : $i18n.t('Stopped')}</td
										>
										<td class="px-3 py-2 font-mono text-gray-500"
											>{shard.lease?.epoch ?? shard.runtime?.lease_epoch ?? '—'}</td
										>
										<td class="px-3 py-2 text-gray-500">{shard.runtime?.restart_count ?? 0}</td>
										<td class="px-3 py-2 text-gray-500"
											>{circuitStateLabel(shard.runtime?.circuit_state)}</td
										>
										<td class="px-3 py-2 text-right">
											<button
												type="button"
												class="text-blue-600 hover:text-blue-800 disabled:opacity-40 dark:text-blue-400"
												disabled={!shard.runtime || operationsBusy}
												on:click={() => resetShardCircuit(shard.id)}
											>
												{$i18n.t('Reset')}
											</button>
										</td>
									</tr>
								{:else}
									<tr
										><td colspan="7" class="px-3 py-6 text-center text-gray-400"
											>{$i18n.t('No active bot shards.')}</td
										></tr
									>
								{/each}
							</tbody>
						</table>
					</div>

					{#if rebalancePreview}
						<div class="mt-2 border border-gray-100/80 px-3 py-2 dark:border-white/[0.06]">
							<div class="text-xs font-medium text-gray-700 dark:text-gray-300">
								{$i18n.t('Rebalance preview')} · {schedulerModeLabel(rebalancePreview.mode)}
							</div>
							<div class="mt-1 text-[0.6875rem] text-gray-500">
								{rebalancePreview.plan.moves.length
									? $i18n.t('{{count}} proposed moves', {
											count: rebalancePreview.plan.moves.length
										})
									: $i18n.t('No moves proposed')}
							</div>
						</div>
					{/if}
				{/if}
			</AdminSettingSection>

			<fieldset
				disabled={!$config?.features?.enable_tool_servers}
				class="min-w-0 disabled:opacity-50"
			>
				<AdminSettingSection title={$i18n.t('settings.admin.integrations.sections.tools.title')}>
					<div>
						<div class="mb-2 flex items-center justify-between">
							<Tooltip
								content={$i18n.t('Connect MCP or OpenAPI servers that give models tools.')}
								placement="top-start"
								className="w-fit"
							>
								<div
									class="text-xs text-base-800 dark:text-base-200 underline decoration-dotted decoration-base-400/70 underline-offset-4 dark:decoration-base-500 cursor-help"
								>
									{$i18n.t('settings.admin.integrations.connectors.label')}
								</div>
							</Tooltip>

							<Dropdown closeOnSelect align="end">
								<button
									aria-label={$i18n.t('settings.admin.integrations.addConnection.label')}
									title={$i18n.t('settings.admin.integrations.addConnection.label')}
									disabled={servers === null}
									class="flex size-6 items-center justify-center rounded-lg text-base-400 transition-colors hover:bg-base-1000/5 hover:text-base-900 aria-expanded:bg-base-1000/5 aria-expanded:text-base-900 disabled:opacity-50 disabled:pointer-events-none dark:text-base-600 dark:hover:bg-base-0/5 dark:hover:text-base-0 dark:aria-expanded:bg-base-0/5 dark:aria-expanded:text-base-0"
									type="button"
								>
									<Plus />
								</button>

								<div slot="content">
									<DropdownMenu className="min-w-[10.625rem] shadow-sm">
										{#if !$config?.features?.offline_mode}
											<button
												class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
												type="button"
												on:click={() => (showConnectorCatalogModal = true)}
											>
												<GlobeAlt className="size-3.5 shrink-0" />
												{$i18n.t('settings.admin.integrations.searchConnectors.label')}
											</button>
											<hr class="mx-1 my-0.5 border-base-50/30 dark:border-base-800/30" />
										{/if}
										<button
											class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
											type="button"
											on:click={() => {
												catalogConnector = null;
												addOpenAPIConnection = false;
												showConnectionModal = true;
											}}
										>
											<Server className="size-3.5 shrink-0" />
											{$i18n.t('settings.admin.integrations.mcp.label')}
										</button>
										<button
											class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
											type="button"
											on:click={() => {
												catalogConnector = null;
												addOpenAPIConnection = true;
												showConnectionModal = true;
											}}
										>
											<CodeBracket className="size-3.5 shrink-0" />
											{$i18n.t('settings.admin.integrations.openApi.label')}
										</button>
									</DropdownMenu>
								</div>
							</Dropdown>
						</div>

						<div class="flex flex-col gap-1">
							{#each servers ?? [] as server, idx}
								<Connection
									bind:connection={server}
									onSubmit={() => {
										updateHandler();
									}}
									onDelete={() => {
										servers = (servers ?? []).filter((_, i) => i !== idx);
										updateHandler();
									}}
								/>
							{/each}
						</div>

						{#if (servers ?? []).length === 0}
							<div class="text-[0.6875rem] text-base-500 dark:text-base-400">
								{servers === null
									? $i18n.t('Failed to load connections')
									: $i18n.t('No connectors configured.')}
							</div>
						{/if}
					</div>
				</AdminSettingSection>

				<AdminSettingSection title={$i18n.t('settings.admin.integrations.sections.machines.title')}>
					<div>
						<div class="mb-2 flex items-center justify-between">
							<div class="flex items-center gap-1.5 text-xs text-base-800 dark:text-base-200">
								<Tooltip
									content={$i18n.t(
										'Machines run Open Terminal. Admins and users granted access can browse files and use terminal tools on them.'
									)}
									placement="top-start"
									className="w-fit"
								>
									<div
										class="underline decoration-dotted decoration-base-400/70 underline-offset-4 dark:decoration-base-500 cursor-help"
									>
										{$i18n.t('settings.admin.integrations.openTerminal.label')}
									</div>
								</Tooltip>
								<Tooltip content={$i18n.t('Learn more about Open Terminal')}>
									<a
										class="text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
										href="https://github.com/open-webui/open-terminal"
										target="_blank"
										rel="noopener noreferrer"
										aria-label={$i18n.t('Learn more about Open Terminal')}>↗</a
									>
								</Tooltip>
							</div>

							<Tooltip content={$i18n.t('Add Machine')}>
								<button
									aria-label={$i18n.t('Add Machine')}
									disabled={machineConnections === null}
									class="flex size-6 items-center justify-center rounded-lg text-base-400 transition-colors hover:bg-base-1000/5 hover:text-base-900 disabled:opacity-50 disabled:pointer-events-none dark:text-base-600 dark:hover:bg-base-0/5 dark:hover:text-base-0"
									on:click={() => {
										editMachineIdx = null;
										showAddMachineModal = true;
									}}
									type="button"
								>
									<Plus />
								</button>
							</Tooltip>
						</div>

						<div class="flex flex-col gap-1.5">
							{#each machineConnections ?? [] as connection, idx}
								{@const server = writable.find((c) => c.id === connection.id)}
								<div class="group/setting-row flex w-full gap-2 items-center">
									<Tooltip className="w-full relative" content={''} placement="top-start">
										<div class="flex w-full">
											<div
												class="flex-1 relative flex gap-1.5 items-center {connection?.enabled ===
												false
													? 'opacity-50'
													: ''}"
											>
												<Tooltip
													content={$i18n.t('settings.admin.integrations.openTerminal.label')}
												>
													<Cloud className="size-4" strokeWidth="1.5" />
												</Tooltip>

												<button
													type="button"
													on:click={() => {
														editMachineIdx = idx;
														showAddMachineModal = true;
													}}
													class="outline-hidden w-full min-w-0 truncate text-start cursor-pointer bg-transparent text-xs text-base-800 dark:text-base-200 transition-colors duration-150 group-hover/setting-row:text-base-900 group-focus-within/setting-row:text-base-900 dark:group-hover/setting-row:text-white dark:group-focus-within/setting-row:text-white"
												>
													{connection.name ||
														(connection.local ? $i18n.t('Local') : connection.url) ||
														$i18n.t('New Machine')}
												</button>
											</div>
										</div>
									</Tooltip>

									<div class="flex gap-1 items-center">
										{#if server}
											<Tooltip content={$i18n.t('New machine')}>
												<button
													aria-label={`${$i18n.t('New machine')}: ${server.name}`}
													class="flex size-6 items-center justify-center rounded-lg text-base-400 transition-colors hover:bg-base-1000/5 hover:text-base-900 dark:text-base-600 dark:hover:bg-base-0/5 dark:hover:text-base-0"
													on:click={() => openMachine(server)}
													type="button"
												>
													<Plus />
												</button>
											</Tooltip>
										{/if}

										<Tooltip content={$i18n.t('Configure')}>
											<button
												aria-label={$i18n.t('Configure')}
												class="self-center p-1 bg-transparent hover:bg-base-1000/5 dark:hover:bg-base-0/5 rounded-lg transition"
												on:click={() => {
													editMachineIdx = idx;
													showAddMachineModal = true;
												}}
												type="button"
											>
												<Cog6 />
											</button>
										</Tooltip>

										<Tooltip
											content={connection?.enabled !== false
												? $i18n.t('Enabled')
												: $i18n.t('Disabled')}
										>
											<Switch
												id={`terminal-${idx}-control`}
												state={connection?.enabled !== false}
												ariaLabel={`${$i18n.t('Enabled')}: ${connection.name || (connection.local ? $i18n.t('Local') : connection.url) || $i18n.t('New Machine')}`}
												on:change={() => {
													machineConnections = (machineConnections ?? []).map((c, i) =>
														i === idx ? { ...c, enabled: !(c?.enabled !== false) } : c
													);
													saveMachines();
												}}
											/>
										</Tooltip>
									</div>
								</div>
								{#if server}
									{#each machinesOf($machines, server.id) as machine (machine.id)}
										<!-- The name lines up with the connection's name, the gear with its gear. -->
										<div
											class="group/setting-row flex w-full gap-2 items-center ps-[1.375rem] pe-[2.125rem]"
										>
											<button
												type="button"
												on:click={() => openMachine(server, machine.id)}
												class="flex-1 outline-hidden min-w-0 truncate text-start cursor-pointer bg-transparent text-xs text-base-800 dark:text-base-200 transition-colors duration-150 group-hover/setting-row:text-base-900 group-focus-within/setting-row:text-base-900 dark:group-hover/setting-row:text-white dark:group-focus-within/setting-row:text-white"
											>
												{machine.name}
											</button>

											<Tooltip content={$i18n.t('Configure')}>
												<button
													aria-label={`${$i18n.t('Configure')}: ${machine.name}`}
													class="self-center p-1 bg-transparent hover:bg-base-1000/5 dark:hover:bg-base-0/5 rounded-lg transition"
													on:click={() => openMachine(server, machine.id)}
													type="button"
												>
													<Cog6 />
												</button>
											</Tooltip>
										</div>
									{/each}
								{/if}
							{/each}
						</div>

						{#if (machineConnections ?? []).length === 0}
							<div class="text-[0.6875rem] text-base-500 dark:text-base-400">
								{machineConnections === null
									? $i18n.t('Failed to load machines')
									: $i18n.t('No machines configured.')}
							</div>
						{/if}
					</div>
				</AdminSettingSection>
			</fieldset>

			<AdminSettingSection title={$i18n.t('settings.admin.integrations.sections.knowledge.title')}>
				<ExternalKnowledge bind:loaded={knowledgeLoaded} />
			</AdminSettingSection>

			{#if $config?.features?.enable_apps}
				<Apps bind:loaded={appsLoaded} />
			{/if}
		</div>
	</div>

	<div class="flex justify-end pt-3 text-sm font-normal">
		<button
			class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
			type="submit"
			disabled={!loaded || servers === null}
		>
			{$i18n.t('Save')}
		</button>
	</div>
</form>
