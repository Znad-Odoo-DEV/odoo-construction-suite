import { browser } from "@web/core/browser/browser";
import { cookie } from "@web/core/browser/cookie";
import { localization } from "@web/core/l10n/localization";
import { _t } from "@web/core/l10n/translation";
import { formatFloat } from "@web/core/utils/numbers";
import { formatCompact, formatMoney, formatPercent, isMissing } from "./formatters";

/**
 * Chart.js configurations of the Progress and Planning dashboard.
 *
 * Colour follows the series, never its rank: budget is always blue, actual
 * always orange, and so on, in light and in dark mode. The two palettes were
 * checked for colour-blind separation against their own surface; the dark one
 * is its own set of steps, not an automatic flip of the light one.
 */
const PALETTES = {
    light: {
        blue: "#3188E6",
        orange: "#D2691E",
        purple: "#7F4295",
        teal: "#00A78D",
        gold: "#B07F12",
        other: "#A4A8B6",
    },
    dark: {
        blue: "#3A8EE0",
        orange: "#D06A22",
        purple: "#9B63B3",
        teal: "#00A08A",
        gold: "#B8860B",
        other: "#6B7080",
    },
};

/** The slices of the doughnut, in a fixed order; the rest folds into "Other". */
export const SLICE_KEYS = ["blue", "orange", "purple", "teal", "gold"];

/** The series colours the stylesheet sets (`--construction-c-blue`...), else the defaults. */
function readPalette(read, fallback) {
    const palette = {};
    for (const key of Object.keys(fallback)) {
        palette[key] = read(`--construction-c-${key}`) || fallback[key];
    }
    return palette;
}

/**
 * Reads the theme from the CSS custom properties the dashboard's stylesheet
 * sets (they follow the light or dark asset bundle), with safe defaults.
 *
 * @param {HTMLElement} [el]
 */
export function readChartTheme(el) {
    const style = el ? getComputedStyle(el) : null;
    const read = (name) => (style ? style.getPropertyValue(name).trim() : "");
    const dark = read("--construction-scheme") === "dark" || cookie.get("color_scheme") === "dark";
    let reducedMotion = false;
    try {
        reducedMotion = browser.matchMedia("(prefers-reduced-motion: reduce)").matches;
    } catch {
        reducedMotion = false;
    }
    return {
        dark,
        rtl: localization.direction === "rtl",
        reducedMotion,
        text: read("--construction-chart-text") || (dark ? "#C9CDD4" : "#374151"),
        muted: read("--construction-chart-muted") || (dark ? "#9AA0AA" : "#6B7280"),
        grid: read("--construction-chart-grid") || (dark ? "rgba(255, 255, 255, 0.08)" : "rgba(17, 24, 39, 0.07)"),
        surface: read("--construction-surface") || (dark ? "#262A36" : "#FFFFFF"),
        fontFamily: (style && style.fontFamily) || undefined,
        palette: readPalette(read, dark ? PALETTES.dark : PALETTES.light),
    };
}

function shorten(label, size = 26) {
    const text = String(label ?? "");
    return text.length > size ? `${text.slice(0, size - 1)}…` : text;
}

function formatQuantity(value) {
    if (isMissing(value)) {
        return "—";
    }
    return formatFloat(value, { digits: [69, 2], trailingZeros: false });
}

function font(theme, size = 12, weight = undefined) {
    return { family: theme.fontFamily, size, weight };
}

function legend(theme) {
    return {
        display: true,
        position: "bottom",
        align: "center",
        rtl: theme.rtl,
        textDirection: theme.rtl ? "rtl" : "ltr",
        labels: {
            color: theme.text,
            font: font(theme, 12),
            usePointStyle: true,
            pointStyle: "rectRounded",
            boxWidth: 8,
            boxHeight: 8,
            padding: 16,
        },
    };
}

function tooltip(theme, callbacks) {
    return {
        rtl: theme.rtl,
        textDirection: theme.rtl ? "rtl" : "ltr",
        backgroundColor: theme.dark ? "#11141C" : "#1F2937",
        titleColor: "#FFFFFF",
        bodyColor: "#E5E7EB",
        footerColor: "#D1D5DB",
        titleFont: font(theme, 12, "600"),
        bodyFont: font(theme, 12),
        footerFont: font(theme, 11, "normal"),
        padding: 10,
        cornerRadius: 6,
        boxPadding: 4,
        usePointStyle: true,
        callbacks,
    };
}

/**
 * Axes of a bar chart. The value axis starts at zero and reads in the short
 * form (1.2M); in right-to-left languages the bars grow from the right and the
 * months run from right to left.
 */
function barScales(theme, { horizontal, stacked = false, valueFormatter = formatCompact }) {
    const valueAxis = {
        beginAtZero: true,
        stacked,
        reverse: horizontal && theme.rtl,
        position: horizontal ? "bottom" : theme.rtl ? "right" : "left",
        grid: { color: theme.grid, drawTicks: false },
        border: { display: false },
        ticks: {
            color: theme.muted,
            font: font(theme, 11),
            padding: 8,
            maxTicksLimit: 6,
            callback: (value) => valueFormatter(value),
        },
    };
    const categoryAxis = {
        stacked,
        reverse: !horizontal && theme.rtl,
        position: horizontal ? (theme.rtl ? "right" : "left") : "bottom",
        grid: { display: false },
        border: { display: false },
        ticks: {
            color: theme.text,
            font: font(theme, 12),
            padding: 6,
            autoSkip: !horizontal,
            maxRotation: 0,
            callback(value) {
                return shorten(this.getLabelForValue(value), horizontal ? 24 : 12);
            },
        },
    };
    return horizontal ? { x: valueAxis, y: categoryAxis } : { x: categoryAxis, y: valueAxis };
}

function barOptions(theme, scales, tooltipCallbacks, { horizontal = false } = {}) {
    const options = {
        responsive: true,
        maintainAspectRatio: false,
        indexAxis: horizontal ? "y" : "x",
        interaction: { mode: "index", intersect: false, axis: horizontal ? "y" : "x" },
        layout: { padding: { top: 4, bottom: 0, left: 4, right: 4 } },
        scales,
        plugins: {
            legend: legend(theme),
            tooltip: tooltip(theme, tooltipCallbacks),
        },
    };
    if (theme.reducedMotion) {
        options.animation = false;
    }
    return options;
}

function bar(label, data, color, extra = {}) {
    return {
        label,
        data,
        backgroundColor: color,
        hoverBackgroundColor: color,
        borderRadius: 4,
        borderSkipped: "start",
        maxBarThickness: 22,
        categoryPercentage: 0.72,
        barPercentage: 0.88,
        ...extra,
    };
}

/** The height a horizontal bar chart needs to give every row room. */
export function horizontalChartHeight(rows, series) {
    return Math.max(220, rows * (series * 14 + 22) + 64);
}

/**
 * The work types worth a bar: those with a budget or a cost, the ten largest.
 * A company's bills list dozens of trades; most have neither yet, and a chart
 * of empty rows says nothing.
 */
export function costRows(byWorkType, limit = 10) {
    return byWorkType
        .filter((row) => row.budget_cost || row.actual_cost)
        .sort(
            (a, b) =>
                Math.max(b.budget_cost, b.actual_cost) - Math.max(a.budget_cost, a.actual_cost)
        )
        .slice(0, limit);
}

/** Budget vs actual cost per work type: horizontal grouped bars. */
export function budgetVsActualConfig(data, theme) {
    const rows = costRows(data.by_work_type);
    const currency = data.currency;
    const { palette } = theme;
    const scales = barScales(theme, { horizontal: true });
    const options = barOptions(theme, scales, {
        label: (ctx) => ` ${ctx.dataset.label}: ${formatMoney(ctx.raw, currency)}`,
        footer: (items) => {
            const row = rows[items[0]?.dataIndex];
            if (!row || !row.budget_cost) {
                return "";
            }
            return _t("Used: %s", formatPercent((row.actual_cost / row.budget_cost) * 100));
        },
    }, { horizontal: true });
    return {
        type: "bar",
        data: {
            labels: rows.map((row) => row.name),
            datasets: [
                bar(
                    _t("Budgeted cost"),
                    rows.map((row) => row.budget_cost || 0),
                    palette.blue
                ),
                bar(
                    _t("Actual cost"),
                    rows.map((row) => row.actual_cost || 0),
                    palette.orange
                ),
            ],
        },
        options,
    };
}

/** BOQ value per work type: a doughnut; the legend is drawn in HTML beside it. */
export function boqDoughnutConfig(data, theme) {
    const slices = data.slices;
    const total = slices.reduce((sum, slice) => sum + slice.value, 0);
    const currency = data.currency;
    const options = {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "70%",
        layout: { padding: 4 },
        plugins: {
            legend: { display: false },
            tooltip: tooltip(theme, {
                label: (ctx) => {
                    const share = total ? formatPercent((ctx.raw / total) * 100) : "";
                    return ` ${ctx.label}: ${formatMoney(ctx.raw, currency)} (${share})`;
                },
            }),
        },
    };
    if (theme.reducedMotion) {
        options.animation = false;
    }
    return {
        type: "doughnut",
        data: {
            labels: slices.map((slice) => slice.name),
            datasets: [
                {
                    data: slices.map((slice) => slice.value),
                    backgroundColor: slices.map((slice) => theme.palette[slice.colorKey]),
                    hoverBackgroundColor: slices.map((slice) => theme.palette[slice.colorKey]),
                    borderColor: theme.surface,
                    hoverBorderColor: theme.surface,
                    borderWidth: 2,
                    hoverOffset: 6,
                },
            ],
        },
        options,
    };
}

/**
 * The fill of an estimated bar: the series colour in diagonal stripes over a
 * light tint of itself, so the month reads as the same series but not as a
 * booked figure. The plain colour where the canvas cannot make a pattern.
 *
 * @param {string} color
 */
export function hatchedFill(color) {
    try {
        const tile = document.createElement("canvas");
        tile.width = 8;
        tile.height = 8;
        const ctx = tile.getContext("2d");
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.3;
        ctx.fillRect(0, 0, 8, 8);
        ctx.globalAlpha = 1;
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        for (const [x0, y0, x1, y1] of [[-2, 10, 10, -2], [-2, 2, 2, -2], [6, 10, 10, 6]]) {
            ctx.moveTo(x0, y0);
            ctx.lineTo(x1, y1);
        }
        ctx.stroke();
        return ctx.createPattern(tile, "repeat") || color;
    } catch {
        return color;
    }
}

/**
 * Monthly cost: stacked bars of materials, purchases, subcontract and, when
 * the server sends it (the right to read labour costs), labour: the payroll
 * booked on the projects, draft or posted. A month with no payroll entry yet
 * has its labour estimated from the timesheets: that bar is hatched and its
 * tooltip says so.
 */
export function monthlyCostConfig(data, theme) {
    const months = data.monthly;
    const currency = data.currency;
    const { palette } = theme;
    const scales = barScales(theme, { horizontal: false, stacked: true });
    const options = barOptions(theme, scales, {
        label: (ctx) => {
            const line = ` ${ctx.dataset.label}: ${formatMoney(ctx.raw, currency)}`;
            return ctx.dataset.sscEstimated?.[ctx.dataIndex]
                ? [line, `   ${_t("estimated from timesheets — no payroll entry yet")}`]
                : line;
        },
        footer: (items) => {
            const total = items.reduce((sum, item) => sum + (item.raw || 0), 0);
            return _t("Total: %s", formatMoney(total, currency));
        },
    });
    // a thin gap in the surface colour between stacked segments
    const segment = { borderColor: theme.surface, borderWidth: { top: 2 }, borderRadius: 0 };
    const series = [
        [_t("Materials"), "materials", palette.blue],
        [_t("Purchases"), "purchases", palette.teal],
        [_t("Subcontract"), "subcontract", palette.purple],
    ];
    const extras = {};
    if (months.some((month) => !isMissing(month.labour))) {
        const estimated = months.map((month) => Boolean(month.labour_estimated));
        let color = palette.gold;
        if (estimated.some(Boolean)) {
            const hatch = hatchedFill(palette.gold);
            color = estimated.map((flag) => (flag ? hatch : palette.gold));
            extras.labour = { sscEstimated: estimated };
        }
        series.push([_t("Labour"), "labour", color]);
    }
    return {
        type: "bar",
        data: {
            labels: months.map((month) => month.label),
            datasets: series.map(([label, key, color], index) =>
                bar(label, months.map((month) => month[key] || 0), color, {
                    // the top segment of the stack has the rounded corners
                    ...(index === series.length - 1 ? { ...segment, borderRadius: 4 } : segment),
                    ...extras[key],
                })
            ),
        },
        options,
    };
}

/**
 * The S-curve: planned value, earned value and actual cost, each cumulative
 * from the start, at the end of each of the last 12 months. A series the
 * server could not work out (no baseline programme, no measurement) has null
 * points and no line.
 */
export function sCurveConfig(data, theme) {
    const points = data.s_curve;
    const currency = data.currency;
    const { palette } = theme;
    const line = (label, key, color, extra = {}) => ({
        label,
        data: points.map((point) => (isMissing(point[key]) ? null : point[key])),
        borderColor: color,
        backgroundColor: color,
        pointBackgroundColor: color,
        pointBorderColor: theme.surface,
        pointBorderWidth: 1.5,
        pointRadius: 3,
        pointHoverRadius: 5,
        borderWidth: 2.5,
        tension: 0.25,
        spanGaps: false,
        ...extra,
    });
    const datasets = [];
    if (points.some((point) => !isMissing(point.planned))) {
        datasets.push(line(_t("Planned Value"), "planned", palette.blue, { borderDash: [6, 4] }));
    }
    if (points.some((point) => !isMissing(point.earned))) {
        datasets.push(line(_t("Earned Value"), "earned", palette.teal));
    }
    datasets.push(line(_t("Actual Cost"), "actual", palette.orange));
    const scales = barScales(theme, { horizontal: false });
    scales.x.grid = { display: false };
    const options = barOptions(theme, scales, {
        label: (ctx) => ` ${ctx.dataset.label}: ${formatMoney(ctx.raw, currency)}`,
    });
    return { type: "line", data: { labels: points.map((point) => point.label), datasets }, options };
}

/**
 * Top materials: budget and issued quantities, each in the product's own unit.
 */
export function topMaterialsConfig(data, theme) {
    const rows = data.top_materials;
    const { palette } = theme;
    const scales = barScales(theme, { horizontal: true });
    const options = barOptions(theme, scales, {
        label: (ctx) => {
            const row = rows[ctx.dataIndex];
            const unit = row?.uom ? ` ${row.uom}` : "";
            return ` ${ctx.dataset.label}: ${formatQuantity(ctx.raw)}${unit}`;
        },
    }, { horizontal: true });
    const datasets = [
        bar(
            _t("Budget"),
            rows.map((row) => row.budget || 0),
            palette.blue
        ),
    ];
    datasets.push(
        bar(
            _t("Issued"),
            rows.map((row) => row.issued || 0),
            palette.orange
        )
    );
    return {
        type: "bar",
        data: {
            labels: rows.map((row) => (row.uom ? `${row.name} (${row.uom})` : row.name)),
            datasets,
        },
        options,
    };
}
