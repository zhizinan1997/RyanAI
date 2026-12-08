// datetime-local holds wall-clock fields, not an ISO timestamp in UTC.
function formatLocalMinute(date) {
	const pad = (part) => String(part).padStart(2, '0');
	return `${String(date.getFullYear()).padStart(4, '0')}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function defaultCreditLogCutoff(now = new Date()) {
	const target = new Date(now.getTime());
	const day = target.getDate();
	// Clamp March 31 to February's last day rather than spilling into March.
	target.setDate(1);
	target.setMonth(target.getMonth() - 1);
	const monthEnd = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate();
	target.setDate(Math.min(day, monthEnd));
	return formatLocalMinute(target);
}

export function parseCreditLogCutoff(value) {
	if (typeof value !== 'string' || !/^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(value)) return null;
	const date = new Date(value);
	// Reject invalid dates and spring-forward gaps instead of silently deleting up to a later hour.
	if (!(date.getTime() > 0) || formatLocalMinute(date) !== value) return null;
	return Math.floor(date.getTime() / 1000);
}
