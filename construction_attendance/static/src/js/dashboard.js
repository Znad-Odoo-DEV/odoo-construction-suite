/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadJS } from "@web/core/assets";
import { Component, onWillStart, onWillUnmount, proxy, signal, useProps } from "@odoo/owl";
import { useLayoutEffect } from "@web/owl2/utils";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

// Professional, high-contrast palette. Readable in both light and dark, and
// distinct enough for categorical bars sitting next to each other.
const PALETTE = [
    "#714B67", "#017E84", "#F06050", "#6EC1A7", "#F4A261", "#5B8FF9",
    "#B37FEB", "#E8684A", "#5AD8A6", "#945FB9", "#FF9F40", "#4BC0C0",
];
const PRESENT_COLOR = "#017E84";
const ABSENT_COLOR = "#F06050";

// Single-series charts, declared once so the setup stays flat.
const CHARTS = [
    { key: "absence_overview", ref: "absenceOverview", type: "doughnut" },
    { key: "top_absences", ref: "topAbsences", type: "bar", horizontal: true, tall: true },
    { key: "absence_by_project", ref: "absenceByProject", type: "bar" },
    { key: "leave_distribution", ref: "leaveDistribution", type: "bar" },
    { key: "overtime_by_project", ref: "overtimeByProject", type: "bar", hours: true },
];

export class ConstructionAttendanceDashboard extends Component {
    static template = "construction_attendance.Dashboard";
    props = useProps({ ...standardActionServiceProps });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({
            loading: true,
            data: null,
            dateFrom: false,
            dateTo: false,
        });
        this.charts = {};
        this.refs = {};
        for (const cfg of CHARTS) {
            this.refs[cfg.ref] = signal.ref();
        }
        this.trendRef = signal.ref();

        onWillStart(async () => {
            await loadJS("/web/static/lib/Chart/Chart.js");
            await this.loadData();
        });

        // Redraw whenever a fresh dataset arrives (initial load or filter change).
        useLayoutEffect(
            () => {
                if (!this.state.loading && this.state.data) {
                    this.renderCharts();
                }
                return () => this.destroyCharts();
            },
            () => [this.state.data]
        );

        onWillUnmount(() => this.destroyCharts());
    }

    async loadData() {
        this.state.loading = true;
        const data = await this.orm.call(
            "construction.attendance.dashboard", "get_dashboard_data",
            [this.state.dateFrom || null, this.state.dateTo || null]
        );
        this.state.dateFrom = data.date_from;
        this.state.dateTo = data.date_to;
        this.state.data = data;
        this.state.loading = false;
    }

    onDateFromChange(ev) {
        this.state.dateFrom = ev.target.value;
        this.loadData();
    }

    onDateToChange(ev) {
        this.state.dateTo = ev.target.value;
        this.loadData();
    }

    // ------------------------------------------------------------------
    // Formatting
    // ------------------------------------------------------------------
    formatInt(value) {
        return (value || 0).toLocaleString();
    }

    formatPct(value) {
        return `${(value || 0).toFixed(1)}%`;
    }

    formatHours(value) {
        if (!value) {
            return "-";
        }
        const h = Math.floor(value);
        const m = Math.round((value - h) * 60);
        return `${h}h ${String(m).padStart(2, "0")}m`;
    }

    formatDateTime(value) {
        return value && value !== "-" ? value : "-";
    }

    // Tall inner height so many-category charts scroll instead of cramming.
    tallHeight(key) {
        const n = this.state.data ? (this.state.data[key].labels || []).length : 0;
        return Math.max(280, n * 30);
    }

    // ------------------------------------------------------------------
    // KPI drill-downs -> filtered attendance lines
    // ------------------------------------------------------------------
    _rangeDomain() {
        return [
            ["date", ">=", this.state.dateFrom],
            ["date", "<=", this.state.dateTo],
        ];
    }

    _openLines(name, extraDomain) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: name,
            res_model: "construction.attendance.line",
            domain: this._rangeDomain().concat(extraDomain),
            views: [[false, "list"], [false, "form"]],
            target: "current",
        });
    }

    openAttendance() {
        this._openLines("Attendance – Present", [["first_punch", "!=", false]]);
    }

    openAbsences() {
        this._openLines("Absences", [["absent", "=", true]]);
    }

    openOnLeave() {
        this._openLines("On Leave", [["on_leave", "=", true]]);
    }

    openMissingCheckout() {
        this._openLines("Missing Check-Out", [["missing_checkout", "=", true]]);
    }

    openNoReason() {
        // The same lines the card counts (construction_attendance_dashboard.py
        // no_reason_dom): no badge, not on leave, not office staff.
        this._openLines("No Attendance Reason", [
            ["attendance_id", "=", false],
            ["on_leave", "=", false],
            ["employee_type", "!=", "employee"],
        ]);
    }

    // Overtime pivots: regular vs off-day OT hours, per project / per employee.
    _openOvertimePivot(name, rowGroupby) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: name,
            res_model: "construction.attendance.line",
            domain: this._rangeDomain().concat([["total_ot", ">", 0]]),
            views: [[false, "pivot"], [false, "list"]],
            target: "current",
            context: {
                pivot_measures: ["total_ot"],
                pivot_row_groupby: rowGroupby,
                pivot_column_groupby: ["attendance_type"],
            },
        });
    }

    openOvertimeByProject() {
        this._openOvertimePivot("Overtime by Project", ["project_id"]);
    }

    openOvertimeByEmployee() {
        this._openOvertimePivot("Overtime by Employee", ["employee_id", "project_id"]);
    }

    // ------------------------------------------------------------------
    // Charts
    // ------------------------------------------------------------------
    destroyCharts() {
        for (const chart of Object.values(this.charts)) {
            chart.destroy();
        }
        this.charts = {};
    }

    renderCharts() {
        this.destroyCharts();
        for (const cfg of CHARTS) {
            const canvas = this.refs[cfg.ref]();
            const dataset = this.state.data[cfg.key];
            if (canvas && dataset) {
                this.charts[cfg.key] = new Chart(canvas, this.chartConfig(cfg, dataset));
            }
        }
        this.renderTrend();
    }

    chartConfig(cfg, dataset) {
        const isDoughnut = cfg.type === "doughnut";
        const colors = dataset.labels.map((_, i) => PALETTE[i % PALETTE.length]);
        const fmt = cfg.hours ? (v) => this.formatHours(v) : (v) => this.formatInt(v);

        return {
            type: cfg.type,
            data: {
                labels: dataset.labels,
                datasets: [{
                    label: "",
                    data: dataset.data,
                    backgroundColor: isDoughnut || cfg.horizontal ? colors : PALETTE[0],
                    borderColor: isDoughnut ? "#ffffff" : undefined,
                    borderWidth: isDoughnut ? 2 : 0,
                    borderRadius: isDoughnut ? 0 : 6,
                    maxBarThickness: 34,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                indexAxis: cfg.horizontal ? "y" : "x",
                plugins: {
                    legend: { display: isDoughnut, position: "right" },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => {
                                const raw = isDoughnut
                                    ? ctx.parsed
                                    : ctx.parsed[cfg.horizontal ? "x" : "y"];
                                return ` ${fmt(raw)}`;
                            },
                        },
                    },
                },
                scales: isDoughnut ? {} : {
                    x: {
                        ticks: {
                            callback: cfg.horizontal ? (v) => fmt(v) : undefined,
                            autoSkip: !cfg.horizontal,
                            maxRotation: cfg.horizontal ? 0 : 60,
                        },
                        grid: { display: cfg.horizontal },
                    },
                    y: {
                        ticks: { callback: cfg.horizontal ? undefined : (v) => fmt(v), autoSkip: false },
                        grid: { display: !cfg.horizontal },
                    },
                },
            },
        };
    }

    renderTrend() {
        const canvas = this.trendRef();
        const dataset = this.state.data.attendance_trend;
        if (!canvas || !dataset) {
            return;
        }
        this.charts.attendance_trend = new Chart(canvas, {
            type: "line",
            data: {
                labels: dataset.labels,
                datasets: [
                    {
                        label: "Present",
                        data: dataset.present,
                        borderColor: PRESENT_COLOR,
                        backgroundColor: "rgba(1, 126, 132, 0.12)",
                        fill: true,
                        tension: 0.3,
                        borderWidth: 2,
                        pointRadius: 2,
                    },
                    {
                        label: "Absent",
                        data: dataset.absent,
                        borderColor: ABSENT_COLOR,
                        backgroundColor: "rgba(240, 96, 80, 0.12)",
                        fill: true,
                        tension: 0.3,
                        borderWidth: 2,
                        pointRadius: 2,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                plugins: { legend: { display: true, position: "top" } },
                scales: {
                    y: { beginAtZero: true, ticks: { precision: 0 } },
                    x: { ticks: { autoSkip: true, maxTicksLimit: 15, maxRotation: 60 } },
                },
            },
        });
    }
}

registry.category("actions").add("construction_attendance_dashboard", ConstructionAttendanceDashboard);
