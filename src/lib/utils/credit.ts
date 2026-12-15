type Translate = (key: string, options?: Record<string, unknown>) => string;

export type CreditLogUsage = {
	total_price?: number | string | null;
	call_price?: number | string | null;
	prompt_unit_price?: number | string | null;
	completion_unit_price?: number | string | null;
	prompt_tokens?: number | null;
	completion_tokens?: number | null;
	custom_fee?: number | string | null;
	custom_fee_detail?: Record<string, number | string> | null;
	features?: string[];
	is_empty_response?: boolean;
	empty_no_cost?: boolean;
};

export type CreditLog = {
	id: string;
	user_id?: string;
	username?: string;
	credit: number | string;
	created_at: number;
	detail?: {
		desc?: string;
		kind?: string;
		amount?: number | string | null;
		pending?: boolean;
		refunded?: boolean;
		api_params?: {
			model?: { id?: string | null; name?: string | null } | null;
			chat_id?: string | null;
			message_id?: string | null;
		} | null;
		usage?: CreditLogUsage | null;
	} | null;
};

const toNumber = (value: unknown): number | null => {
	if (value === null || value === undefined || value === '') return null;
	const number = typeof value === 'number' ? value : Number(value);
	return Number.isFinite(number) ? number : null;
};

/** A balance or amount as plain text: at most 6 decimals, no trailing zeros, no exponent. */
export const formatCredit = (value: unknown): string => {
	const number = toNumber(value) ?? 0;
	const rounded = Math.round(number * 1e6) / 1e6;
	const text = new Intl.NumberFormat('en-US', {
		maximumFractionDigits: 6,
		useGrouping: false
	}).format(rounded);
	return text === '-0' ? '0' : text;
};

/** Signed balance change of a log entry, or null when it cannot be told. */
export const creditLogAmount = (log: CreditLog): number | null => {
	const amount = toNumber(log?.detail?.amount);
	if (amount !== null) return amount;
	// Rows written before amounts were recorded: a charge stores its price.
	const price = toNumber(log?.detail?.usage?.total_price);
	return price !== null ? -price : null;
};

export const formatCreditAmount = (amount: number | null): string => {
	if (amount === null) return '- -';
	const text = formatCredit(amount);
	return amount > 0 && text !== '0' ? `+${text}` : text;
};

// Each label is translated with a literal key so the i18n parser keeps it.
const featureLabel = (feature: string, t: Translate): string => {
	switch (feature) {
		case 'web_search':
			return t('Web Search');
		case 'image_generation':
			return t('Image Generation');
		case 'code_interpreter':
			return t('Code Execution');
		case 'direct_tool_servers':
			return t('Direct Tool Servers');
		default:
			return t('Feature');
	}
};

/** What a log entry was for, in the reader's language. */
export const describeCreditLog = (log: CreditLog, t: Translate): string => {
	const detail = log?.detail ?? {};
	const usage = detail.usage ?? {};
	const kind =
		detail.kind ||
		(usage && toNumber(usage.total_price) !== null
			? 'usage'
			: (detail.desc ?? '').startsWith('updated by ')
				? 'admin_set'
				: '');

	switch (kind) {
		case 'usage':
			if (detail.pending) return t('In progress');
			if (detail.refunded) {
				return usage.is_empty_response ? t('Empty response, not charged') : t('Failed, refunded');
			}
			if (toNumber(usage.total_price) === 0) return t('Free');
			return t('Model call');
		case 'feature':
			return featureLabel(usage.features?.[0] ?? '', t);
		case 'admin_set':
			return t('Set by administrator');
		case 'admin_add':
			return t('Adjusted by administrator');
		case 'checkin':
			return t('Daily Check-in');
		case 'daily_reset':
			return t('Daily reset');
		default:
			return detail.desc || '- -';
	}
};

/** Token counts of one reply, summed over all its model calls. Null where the provider gave none. */
export type MessageTokens = {
	input: number | null;
	output: number | null;
	total: number | null;
	cached: number | null;
	cacheWrite: number | null;
	reasoning: number | null;
	estimated: boolean;
};

const firstNumber = (...values: unknown[]): number | null => {
	for (const value of values) {
		const number = toNumber(value);
		if (number !== null) return number;
	}
	return null;
};

export const messageTokens = (usage: any): MessageTokens => {
	const u = usage ?? {};
	// input_tokens / output_tokens are the totals over every call of the reply;
	// prompt_tokens / completion_tokens only hold the last call.
	const input = firstNumber(u.input_tokens, u.prompt_tokens, u.prompt_eval_count);
	const output = firstNumber(u.output_tokens, u.completion_tokens, u.eval_count);
	return {
		input,
		output,
		total:
			firstNumber(u.total_tokens) ?? (input !== null && output !== null ? input + output : null),
		cached: firstNumber(
			u.prompt_tokens_details?.cached_tokens,
			u.input_tokens_details?.cached_tokens,
			u.cache_read_input_tokens
		),
		cacheWrite: firstNumber(u.cache_creation_input_tokens),
		reasoning: firstNumber(
			u.completion_tokens_details?.reasoning_tokens,
			u.output_tokens_details?.reasoning_tokens
		),
		// Billing counted the tokens itself because the provider returned none.
		estimated: u.cost_detail?.is_calculate === true
	};
};

/** Credits a reply cost, as recorded on the message; null when billing recorded nothing. */
export const messageCreditCost = (usage: any): number | null => toNumber(usage?.total_cost);

/** One charge of a reply: what it was for, what it cost and how that was worked out. */
export type ChargeLine = {
	label: string;
	amount: number;
	notes: string[];
};

export const describeCharge = (log: CreditLog, t: Translate): ChargeLine => {
	const detail = log?.detail ?? {};
	const usage = detail.usage ?? {};
	const amount = -(creditLogAmount(log) ?? 0) + 0;

	if (detail.kind === 'feature') {
		return {
			label: featureLabel(usage.features?.[0] ?? '', t),
			amount,
			notes: [t('Charged once per use')]
		};
	}

	const model = detail.api_params?.model;
	const label = model?.name || model?.id || t('Model call');
	if (detail.pending) return { label, amount, notes: [t('In progress')] };
	if (detail.refunded) {
		return {
			label,
			amount: 0,
			notes: [usage.is_empty_response ? t('Empty response, not charged') : t('Failed, refunded')]
		};
	}

	const notes: string[] = [];
	const callPrice = toNumber(usage.call_price) ?? 0;
	if (callPrice > 0) notes.push(t('Per call {{price}}', { price: formatCredit(callPrice) }));
	// call_price already includes any raise to the minimum cost per request.
	for (const [name, fee] of Object.entries(usage.custom_fee_detail ?? {})) {
		const value = toNumber(fee) ?? 0;
		if (value > 0) notes.push(`${name} +${formatCredit(value)}`);
	}
	if (amount === 0 && notes.length === 0) notes.push(t('Free'));
	return { label, amount, notes };
};
