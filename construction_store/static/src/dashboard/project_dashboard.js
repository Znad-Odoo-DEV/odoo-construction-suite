import { Component, markRaw, useState } from "@odoo/owl";
import { DateTimeInput } from "@web/core/datetime/datetime_input";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { deserializeDate, formatDate, serializeDate } from "@web/core/l10n/dates";
import { localization } from "@web/core/l10n/localization";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

import {
    SLICE_KEYS,
    boqDoughnutConfig,
    budgetVsActualConfig,
    costRows,
    horizontalChartHeight,
    monthlyCostConfig,
    sCurveConfig,
    topMaterialsConfig,
} from "./chart_configs";
import { DashboardChart } from "./dashboard_chart";
import {
    NO_VALUE,
    budgetTone,
    formatMoney,
    formatMoneyCompact,
    formatIndex,
    formatNumber,
    formatPercent,
    indexTone,
    isMissing,
} from "./formatters";
import { KpiCard } from "./kpi_card";

const { DateTime } = luxon;

const LEVEL_ORDER = { danger: 0, warning: 1, info: 2 };
/** The figure behind a card, when the card's own key is not the drill-down's. */
const DRILL_KEYS = { spi: "planned_value" };
const LEVEL_ICONS = {
    danger: "fa-exclamation-circle",
    warning: "fa-exclamation-triangle",
    info: "fa-info-circle",
};

/** Every list the template reads is an array, every figure an object, whatever the server left out. */
function normalize(payload) {
    const data = payload || {};
    return {
        currency: data.currency || {},
        filters: data.filters || {},
        projects: data.projects || [],
        kpis: data.kpis || {},
        by_work_type: data.by_work_type || [],
        monthly: data.monthly || [],
        s_curve: data.s_curve || [],
        top_materials: data.top_materials || [],
        over_budget_items: data.over_budget_items || [],
        subcontracts: data.subcontracts || [],
        alerts: data.alerts || [],
        drill: data.drill || {},
    };
}

/** The BOQ value of the five largest work types, the rest folded into "Other". */
function boqSlices(rows) {
    const positive = rows
        .filter((row) => (row.boq_value || 0) > 0)
        .sort((a, b) => b.boq_value - a.boq_value);
    const total = positive.reduce((sum, row) => sum + row.boq_value, 0);
    const head = positive.slice(0, SLICE_KEYS.length).map((row, index) => ({
        name: row.name,
        value: row.boq_value,
        colorKey: SLICE_KEYS[index],
    }));
    const rest = positive.slice(SLICE_KEYS.length);
    if (rest.length) {
        head.push({
            name: _t("Other"),
            value: rest.reduce((sum, row) => sum + row.boq_value, 0),
            colorKey: "other",
        });
    }
    for (const slice of head) {
        slice.share = total ? (slice.value / total) * 100 : 0;
    }
    return head;
}

/**
 * Progress and Planning > Dashboard.
 *
 * Reads everything with one call, `construction.project.dashboard.get_dashboard_data`,
 * and opens the records behind a figure with the action the server sent for
 * it. The project and date filters call the server again; the last call wins.
 */
export class ConstructionProjectDashboard extends Component {
    static template = "construction_store.ProjectDashboard";
    static components = { DashboardChart, DateTimeInput, Dropdown, DropdownItem, KpiCard, Layout };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.keepLast = new KeepLast();
        this.isRtl = localization.direction === "rtl";
        this.display = { controlPanel: {} };

        const saved = this.props.state?.constructionDashboard || {};
        this.state = useState({
            data: null,
            loading: true,
            failed: false,
            projectIds: saved.projectIds || [],
            dateFrom: saved.dateFrom || false,
            dateTo: saved.dateTo || false,
            projectChoices: saved.projectChoices || [],
            projectSearch: "",
            updatedAt: null,
        });

        // coming back from a list opened here keeps the filters
        useSetupAction({
            getLocalState: () => ({
                constructionDashboard: {
                    projectIds: [...this.state.projectIds],
                    dateFrom: this.state.dateFrom,
                    dateTo: this.state.dateTo,
                    projectChoices: this.state.projectChoices.map(({ id, name }) => ({ id, name })),
                },
            }),
        });

        this.charts = {
            budgetVsActual: budgetVsActualConfig,
            boqDoughnut: boqDoughnutConfig,
            monthly: monthlyCostConfig,
            sCurve: sCurveConfig,
            topMaterials: topMaterialsConfig,
        };

        this.load();
    }

    // -------------------------------------------------------------------------
    // Data
    // -------------------------------------------------------------------------

    get serverFilters() {
        return {
            project_ids: this.state.projectIds.length ? [...this.state.projectIds] : false,
            date_from: this.state.dateFrom || false,
            date_to: this.state.dateTo || false,
        };
    }

    async load() {
        this.state.loading = true;
        try {
            const payload = await this.keepLast.add(
                this.orm.call(
                    "construction.project.dashboard",
                    "get_dashboard_data",
                    [],
                    this.serverFilters
                )
            );
            const data = normalize(payload);
            data.slices = boqSlices(data.by_work_type);
            this.mergeProjectChoices(data.projects);
            // replaced on every load and never mutated: the charts rebuild on a new object only
            this.state.data = markRaw(data);
            this.state.failed = false;
            this.state.updatedAt = DateTime.now().toLocaleString(DateTime.TIME_SIMPLE);
            this.state.loading = false;
        } catch (error) {
            this.state.failed = true;
            this.state.loading = false;
            throw error;
        }
    }

    mergeProjectChoices(projects) {
        const byId = new Map(this.state.projectChoices.map((project) => [project.id, project]));
        for (const project of projects) {
            byId.set(project.id, { id: project.id, name: project.name });
        }
        this.state.projectChoices = [...byId.values()].sort((a, b) =>
            (a.name || "").localeCompare(b.name || "")
        );
    }

    refresh() {
        return this.load();
    }

    // -------------------------------------------------------------------------
    // Filters
    // -------------------------------------------------------------------------

    get hasActiveFilters() {
        return Boolean(this.state.projectIds.length || this.state.dateFrom || this.state.dateTo);
    }

    get projectLabel() {
        const ids = this.state.projectIds;
        if (!ids.length) {
            return _t("All projects");
        }
        if (ids.length === 1) {
            const project = this.state.projectChoices.find((p) => p.id === ids[0]);
            if (project) {
                return project.name;
            }
        }
        return _t("%s projects", ids.length);
    }

    get filteredProjectChoices() {
        const search = this.state.projectSearch.trim().toLowerCase();
        if (!search) {
            return this.state.projectChoices;
        }
        return this.state.projectChoices.filter((project) =>
            (project.name || "").toLowerCase().includes(search)
        );
    }

    isProjectSelected(projectId) {
        return this.state.projectIds.includes(projectId);
    }

    toggleProject(projectId) {
        const ids = this.state.projectIds;
        this.state.projectIds = ids.includes(projectId)
            ? ids.filter((id) => id !== projectId)
            : [...ids, projectId];
        return this.load();
    }

    selectAllProjects() {
        if (!this.state.projectIds.length) {
            return;
        }
        this.state.projectIds = [];
        return this.load();
    }

    get dateFromValue() {
        return this.state.dateFrom ? deserializeDate(this.state.dateFrom) : false;
    }

    get dateToValue() {
        return this.state.dateTo ? deserializeDate(this.state.dateTo) : false;
    }

    onDateFromApply(value) {
        const dateFrom = value ? serializeDate(value) : false;
        if (dateFrom !== this.state.dateFrom) {
            this.state.dateFrom = dateFrom;
            return this.load();
        }
    }

    onDateToApply(value) {
        const dateTo = value ? serializeDate(value) : false;
        if (dateTo !== this.state.dateTo) {
            this.state.dateTo = dateTo;
            return this.load();
        }
    }

    get periodPresets() {
        return [
            { key: "this_month", label: _t("This month") },
            { key: "last_3_months", label: _t("Last 3 months") },
            { key: "year_to_date", label: _t("This year") },
            { key: "last_12_months", label: _t("Last 12 months") },
            { key: "all", label: _t("All dates") },
        ];
    }

    applyPreset(key) {
        const today = DateTime.local().startOf("day");
        const ranges = {
            this_month: [today.startOf("month"), today],
            last_3_months: [today.minus({ months: 2 }).startOf("month"), today],
            year_to_date: [today.startOf("year"), today],
            last_12_months: [today.minus({ months: 11 }).startOf("month"), today],
            all: [false, false],
        };
        const [from, to] = ranges[key] || ranges.all;
        this.state.dateFrom = from ? serializeDate(from) : false;
        this.state.dateTo = to ? serializeDate(to) : false;
        return this.load();
    }

    resetFilters() {
        this.state.projectIds = [];
        this.state.dateFrom = false;
        this.state.dateTo = false;
        return this.load();
    }

    get periodLabel() {
        const { dateFrom, dateTo } = this.state;
        if (!dateFrom && !dateTo) {
            return _t("All dates");
        }
        const from = dateFrom ? formatDate(deserializeDate(dateFrom)) : "…";
        const to = dateTo ? formatDate(deserializeDate(dateTo)) : _t("today");
        return `${from} – ${to}`;
    }

    get updatedLabel() {
        if (!this.state.updatedAt) {
            return "";
        }
        return _t("Updated %s", this.state.updatedAt);
    }

    // -------------------------------------------------------------------------
    // Figures
    // -------------------------------------------------------------------------

    get data() {
        return this.state.data;
    }

    get hasProjects() {
        return Boolean(this.data && this.data.projects.length);
    }

    money(value) {
        return formatMoney(value, this.data.currency);
    }

    moneyCompact(value) {
        return formatMoneyCompact(value, this.data.currency);
    }

    number(value, digits = 0) {
        return formatNumber(value, digits);
    }

    percent(value) {
        return formatPercent(value);
    }

    moneyCard(key, label, icon, caption) {
        const value = this.data.kpis[key];
        return {
            key,
            label,
            icon,
            display: this.moneyCompact(value),
            tooltip: isMissing(value) ? undefined : this.money(value),
            caption,
        };
    }

    get kpiCards() {
        const k = this.data.kpis;
        // The server works the margin out on the items that have a budget rate.
        const margin = !isMissing(k.margin_amount)
            ? k.margin_amount
            : !isMissing(k.boq_value) && !isMissing(k.budget_cost)
              ? k.boq_value - k.budget_cost
              : null;
        const actualPct = k.actual_pct_of_budget;
        const actualTone = budgetTone(actualPct);
        const waiting = k.consumptions_waiting;
        const cards = [
            this.moneyCard(
                "boq_value",
                _t("BOQ Value"),
                "fa-file-text-o",
                _t("Approved bills of quantities")
            ),
            this.moneyCard(
                "budget_cost",
                _t("Budgeted Cost"),
                "fa-calculator",
                _t("Budget rates of the BOQ items")
            ),
            {
                key: "margin_pct",
                label: _t("Budgeted Margin"),
                icon: "fa-line-chart",
                display: this.percent(k.margin_pct),
                tooltip: isMissing(margin) ? undefined : this.money(margin),
                caption: isMissing(margin)
                    ? _t("No BOQ value yet")
                    : _t("%s expected", this.moneyCompact(margin)),
                tone: !isMissing(k.margin_pct) && k.margin_pct < 0 ? "danger" : undefined,
            },
            {
                ...this.moneyCard("actual_cost", _t("Actual Cost"), "fa-money"),
                // The server adds labour only for a user who may read what it costs.
                help:
                    k.labour_state === "ok"
                        ? _t(
                              "Materials issued, direct purchases and subcontract work certified to the BOQ items since the job began, and labour: what the timesheets of the job cost, their hours at the employee's hourly cost, overtime at its factor."
                          )
                        : _t(
                              "Materials issued, direct purchases and subcontract work certified to the BOQ items since the job began. Labour is not included."
                          ),
                caption: isMissing(actualPct)
                    ? _t("No budget to compare with")
                    : _t("%s of the budget", this.percent(actualPct)),
                meter: isMissing(actualPct)
                    ? undefined
                    : {
                          value: actualPct,
                          width: Math.max(0, Math.min(actualPct, 100)),
                          tone: actualTone,
                      },
                tone: actualTone === "danger" ? "danger" : undefined,
            },
            this.moneyCard(
                "materials_issued",
                _t("Materials Issued"),
                "fa-cubes",
                isMissing(k.purchases)
                    ? _t("Issued from the site stores")
                    : _t("Direct purchases: %s", this.moneyCompact(k.purchases))
            ),
            this.moneyCard(
                "subcontract_certified",
                _t("Subcontract Certified"),
                "fa-handshake-o",
                isMissing(k.certified_gross) || !k.certified_gross
                    ? _t("Work certified to subcontractors")
                    : _t("Gross certified: %s", this.moneyCompact(k.certified_gross))
            ),
            this.moneyCard(
                "retention_held",
                _t("Retention Held"),
                "fa-lock",
                _t("Kept back from subcontract certificates")
            ),
            {
                key: "consumptions_waiting",
                label: _t("Consumptions Waiting"),
                icon: "fa-hourglass-half",
                display: this.number(waiting),
                caption: _t("Waiting for an engineer's approval"),
                tone: waiting > 0 ? "warning" : undefined,
            },
        ];
        return cards;
    }

    canOpen(key) {
        return Boolean(this.data && this.data.drill[DRILL_KEYS[key] || key]);
    }

    openDrill(key) {
        return this.openAction(this.data.drill[DRILL_KEYS[key] || key]);
    }

    /**
     * Earned value, cost performance (CPI) and schedule performance (SPI):
     * only when the server could work them out, that is when the projects
     * have approved measurements.
     */
    get evmCards() {
        const k = this.data.kpis;
        if (isMissing(k.earned_value)) {
            return [];
        }
        const cpi = k.cpi;
        const spi = k.spi;
        const withheld = Boolean(k.cost_withheld);
        const coverageNote = isMissing(k.budget_coverage_pct)
            ? undefined
            : _t("Budgeted: %(pct)s of the bill (%(done)s of %(all)s items)", {
                  pct: this.percent(k.budget_coverage_pct),
                  done: k.budget_items,
                  all: k.items_total,
              });
        const labourHelp = {
            ok: _t("The cost is materials issued, direct purchases, subcontract work certified and labour: what the timesheets cost."),
            absent: _t("The cost is materials issued, direct purchases and subcontract work certified. Labour is not counted: there are no timesheets."),
            denied: _t("The cost needs labour, and you may not read hourly costs."),
        }[k.labour_state];
        return [
            {
                key: "earned_value",
                label: _t("Earned Value"),
                icon: "fa-check-square-o",
                display: this.moneyCompact(k.earned_value),
                tooltip: this.money(k.earned_value),
                caption: isMissing(k.progress_pct)
                    ? undefined
                    : _t("%s of the BOQ value", this.percent(k.progress_pct)),
                help:
                    (k.evm_basis === "cost"
                        ? _t(
                              "The budget cost of the work measured: the approved quantities times the budget rate of each item, up to the end date."
                          )
                        : _t(
                              "What the approved measurements are worth at the selling rates of the bill of quantities, up to the end date."
                          )) +
                    " " +
                    _t(
                        "The percentage is what the measurements bill over the BOQ value: what the client sees."
                    ),
                meter: isMissing(k.progress_pct)
                    ? undefined
                    : {
                          value: k.progress_pct,
                          width: Math.max(0, Math.min(k.progress_pct, 100)),
                          tone: "muted",
                      },
            },
            {
                key: "cpi",
                label: _t("CPI"),
                icon: "fa-money",
                display: formatIndex(cpi),
                note: coverageNote,
                caption: isMissing(cpi)
                    ? k.labour_state === "denied"
                        ? _t("Needs the right to read labour costs")
                        : withheld
                          ? _t("Fill the budget rates of the remaining items")
                          : isMissing(k.bac)
                          ? _t("No budget to compare with")
                          : _t("No cost recorded yet")
                    : cpi >= 1
                      ? _t("Work is worth more than it cost")
                      : _t("Work costs more than it is worth"),
                tone: indexTone(cpi),
                help: _t(
                    "Cost Performance Index: the earned value (budget cost of the work done) divided by what the work cost up to the end date. 1 or more is within budget."
                ) + (labourHelp ? ` ${labourHelp}` : ""),
            },
            {
                key: "spi",
                label: _t("SPI"),
                icon: "fa-calendar-check-o",
                display: formatIndex(spi),
                caption: isMissing(spi)
                    ? _t("No baseline programme")
                    : spi >= 1
                      ? _t("On or ahead of the programme")
                      : _t("Behind the programme"),
                tone: indexTone(spi),
                help: _t(
                    "Schedule Performance Index: earned value divided by the value the baseline programme planned by the end date, both on the same basis. 1 or more is on time."
                ),
            },
            {
                key: "eac",
                label: _t("EAC"),
                icon: "fa-bullseye",
                display: this.moneyCompact(k.eac),
                tooltip: isMissing(k.eac) ? undefined : this.money(k.eac),
                caption: isMissing(k.eac)
                    ? withheld
                        ? _t("Fill the budget rates of the remaining items")
                        : _t("No cost index yet")
                    : _t("Expected result: %s", this.moneyCompact(k.boq_value - k.eac)),
                tone: !isMissing(k.eac) && k.eac > k.boq_value ? "danger" : undefined,
                help: _t(
                    "Estimate at completion: the budget cost divided by the CPI. Expected result at completion = contract value (BOQ value) - EAC."
                ) + (labourHelp ? ` ${labourHelp}` : ""),
            },
            {
                key: "margin_to_date",
                label: _t("Margin to Date"),
                icon: "fa-balance-scale",
                display: this.moneyCompact(k.margin_to_date),
                tooltip: isMissing(k.margin_to_date) ? undefined : this.money(k.margin_to_date),
                caption: isMissing(k.margin_to_date)
                    ? k.labour_state === "denied"
                        ? _t("Needs the right to read labour costs")
                        : _t("No measurement yet")
                    : _t("%s billed so far", this.moneyCompact(k.earned_value_selling)),
                tone: !isMissing(k.margin_to_date) && k.margin_to_date < 0 ? "danger" : undefined,
                help: _t(
                    "What the approved measurements bill (at the selling rates) less what the work has cost up to the end date."
                ) + (labourHelp ? ` ${labourHelp}` : ""),
            },
        ];
    }

    get hasSCurve() {
        return this.data.s_curve.some((point) => point.planned || point.earned || point.actual);
    }

    /** Opens a list of the records behind a figure, as sent by the server. */
    openAction(spec) {
        if (!spec || !spec.res_model) {
            return;
        }
        return this.actionService.doAction({
            type: "ir.actions.act_window",
            name: spec.name || _t("Records"),
            res_model: spec.res_model,
            domain: spec.domain || [],
            context: spec.context || {},
            views: spec.views || [
                [false, "list"],
                [false, "form"],
            ],
            target: "current",
        });
    }

    openRecord(resModel, resId) {
        if (!resId) {
            return;
        }
        return this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: resModel,
            res_id: resId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    // alerts ------------------------------------------------------------------

    get alerts() {
        return [...this.data.alerts]
            .filter((alert) => alert.count > 0)
            .sort((a, b) => (LEVEL_ORDER[a.level] ?? 3) - (LEVEL_ORDER[b.level] ?? 3));
    }

    get alertsTotal() {
        return this.alerts.reduce((sum, alert) => sum + alert.count, 0);
    }

    alertIcon(level) {
        return LEVEL_ICONS[level] || LEVEL_ICONS.info;
    }

    alertLevelLabel(level) {
        return (
            {
                danger: _t("Critical"),
                warning: _t("Needs action"),
                info: _t("To check"),
            }[level] || _t("To check")
        );
    }

    get chevronIcon() {
        return this.isRtl ? "fa-angle-left" : "fa-angle-right";
    }

    // charts ------------------------------------------------------------------

    get hasWorkTypeCost() {
        return this.data.by_work_type.some((row) => row.budget_cost || row.actual_cost);
    }

    get workTypeChartHeight() {
        return horizontalChartHeight(costRows(this.data.by_work_type).length, 2);
    }

    get hasBoqValue() {
        return this.data.slices.length > 0;
    }

    get boqTotal() {
        return this.data.slices.reduce((sum, slice) => sum + slice.value, 0);
    }

    get hasMonthlyCost() {
        return this.data.monthly.some(
            (month) => month.materials || month.purchases || month.subcontract || month.labour
        );
    }

    get hasTopMaterials() {
        return this.data.top_materials.some(
            (row) => row.budget || row.issued
        );
    }

    get topMaterialsChartHeight() {
        return horizontalChartHeight(this.data.top_materials.length, 2);
    }

    // tables ------------------------------------------------------------------

    usedBar(item) {
        const used = item.used_pct || 0;
        if (used <= 100) {
            return { base: used, over: 0 };
        }
        // the budget is the share 100/used of the bar, the overrun the rest
        const base = (100 / used) * 100;
        return { base, over: 100 - base };
    }

    usedTone(item) {
        return budgetTone(item.used_pct);
    }

    get noValue() {
        return NO_VALUE;
    }
}

registry.category("actions").add("construction_project_dashboard", ConstructionProjectDashboard);
