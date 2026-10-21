export function cx(...classes) {
  return classes.filter(Boolean).join(" ");
}

export function formatDate(isoString) {
  if (!isoString) return "—";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleString("en-US", {
    month: "short",
    day: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatDateTimeShort(isoString) {
  if (!isoString) return "—";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleString("en-US", {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function timeAgo(isoString) {
  if (!isoString) return "—";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "—";
  const seconds = Math.floor((Date.now() - date.getTime()) / 1000);
  if (seconds < 60) return `${Math.max(seconds, 0)}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

export function formatNumber(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return Number(value).toLocaleString("en-US");
}

export function formatCompact(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(
    Number(value)
  );
}

export function formatCurrency(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return `₹${Number(value).toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
}

export function formatPercent(value, digits = 1) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return `${Number(value).toFixed(digits)}%`;
}

export function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return "—";
  const total = Number(seconds);
  if (Number.isNaN(total)) return "—";
  if (total < 60) return `${total.toFixed(1)}s`;
  const minutes = Math.floor(total / 60);
  const rest = Math.round(total % 60);
  return `${minutes}m ${rest}s`;
}

/** Colour for a 0-100 trust score. */
export function trustTone(score) {
  const value = Number(score) || 0;
  if (value >= 90) return "text-emerald-600 dark:text-emerald-400";
  if (value >= 75) return "text-amber-600 dark:text-amber-400";
  if (value >= 50) return "text-orange-600 dark:text-orange-400";
  return "text-red-600 dark:text-red-400";
}

export function trustBar(score) {
  const value = Number(score) || 0;
  if (value >= 90) return "bg-emerald-600";
  if (value >= 75) return "bg-amber-500";
  if (value >= 50) return "bg-orange-500";
  return "bg-red-600";
}

export function riskBandStyle(band) {
  const styles = {
    critical: "bg-red-600 text-white border-red-600",
    high: "bg-amber-500 text-white border-amber-500",
    medium: "bg-amber-100 text-amber-900 border-amber-300 dark:bg-amber-900/30 dark:text-amber-200 dark:border-amber-700",
    low: "bg-neutral-200 text-neutral-800 border-neutral-200 dark:bg-neutral-800 dark:text-neutral-300 dark:border-neutral-700",
    info: "bg-neutral-100 text-neutral-500 border-neutral-200 dark:bg-neutral-900 dark:text-neutral-400 dark:border-neutral-700",
  };
  return styles[String(band || "info").toLowerCase()] || styles.info;
}

export function severityStyle(severity) {
  const styles = {
    high: "bg-red-600 text-white border-red-600",
    medium: "bg-amber-500 text-white border-amber-500",
    low: "bg-neutral-200 text-neutral-800 border-neutral-200 dark:bg-neutral-800 dark:text-neutral-300 dark:border-neutral-700",
  };
  return styles[String(severity || "low").toLowerCase()] || styles.low;
}

/** Pretty-print a JSON value for the patch/script viewers. */
export function prettyJson(value) {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}
