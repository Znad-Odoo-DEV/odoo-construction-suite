import { localization } from "@web/core/l10n/localization";
import { formatFloat, humanNumber } from "@web/core/utils/numbers";
import { escapeRegExp, nbsp } from "@web/core/utils/strings";

/**
 * Formatting helpers of the Progress and Planning dashboard.
 *
 * The server sends money in the company currency as plain floats together with
 * the currency's symbol, position and digits, so the amounts are formatted here
 * with the user's own separators (the localization) and not with a currency id.
 */

export const NO_VALUE = "—";

export function isMissing(value) {
    return value === null || value === undefined || value === false || Number.isNaN(value);
}

/** 1234567.8 -> "1,234,567.80" (digits decimals, the user's separators). */
export function formatNumber(value, digits = 0) {
    if (isMissing(value)) {
        return NO_VALUE;
    }
    return formatFloat(value, { digits: [69, digits] });
}

/** 1234567.8 -> "1.2M", 850 -> "850": the short form used on the cards and axes. */
export function formatCompact(value) {
    if (isMissing(value)) {
        return NO_VALUE;
    }
    if (Math.abs(value) < 1000) {
        return formatFloat(value, { digits: [69, 0] });
    }
    const text = humanNumber(value, { decimals: 1, minDigits: 1 });
    // "1.0M" reads better as "1M"
    const decimalPoint = escapeRegExp(localization.decimalPoint || ".");
    return text.replace(new RegExp(`${decimalPoint}0(?=\\D*$)`), "");
}

/** Places the currency symbol before or after the amount, as the currency says. */
export function withCurrency(amount, currency) {
    if (!currency || !currency.symbol) {
        return amount;
    }
    return currency.position === "before"
        ? `${currency.symbol}${nbsp}${amount}`
        : `${amount}${nbsp}${currency.symbol}`;
}

/** Full money value with the currency: "12,450,000.00 AED". */
export function formatMoney(value, currency) {
    if (isMissing(value)) {
        return NO_VALUE;
    }
    const digits = currency && Number.isInteger(currency.digits) ? currency.digits : 2;
    return withCurrency(formatFloat(value, { digits: [69, digits] }), currency);
}

/** Short money value with the currency: "12.5M AED". */
export function formatMoneyCompact(value, currency) {
    if (isMissing(value)) {
        return NO_VALUE;
    }
    return withCurrency(formatCompact(value), currency);
}

/** 18.06 -> "18.1%". */
export function formatPercent(value, digits = 1) {
    if (isMissing(value)) {
        return NO_VALUE;
    }
    return `${formatFloat(value, { digits: [69, digits] })}%`;
}

/** 1.2345 -> "1.23": a performance index (CPI, SPI). */
export function formatIndex(value) {
    if (isMissing(value)) {
        return NO_VALUE;
    }
    return formatFloat(value, { digits: [69, 2] });
}

/**
 * The colour of a performance index: green from 1 up (on or better than the
 * plan), amber from 0.9 to 1, red below 0.9, none when it cannot be worked out.
 */
export function indexTone(value) {
    if (isMissing(value)) {
        return undefined;
    }
    if (value >= 1) {
        return "success";
    }
    return value >= 0.9 ? "warning" : "danger";
}

/**
 * The colour of a share of the budget: green below 90%, amber from 90% to 100%,
 * red above 100%, grey when there is no budget to compare with.
 */
export function budgetTone(percent) {
    if (isMissing(percent)) {
        return "muted";
    }
    if (percent > 100) {
        return "danger";
    }
    if (percent >= 90) {
        return "warning";
    }
    return "success";
}
