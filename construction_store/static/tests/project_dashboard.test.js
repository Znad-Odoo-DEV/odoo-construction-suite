import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { beforeEach, describe, expect, test } from "@odoo/hoot";
import { animationFrame, click, queryAll, queryAllTexts, queryOne, waitFor } from "@odoo/hoot-dom";
import {
    contains,
    defineActions,
    defineParams,
    getService,
    mockService,
    mountWebClient,
    onRpc,
} from "@web/../tests/web_test_helpers";
import { setupChartJsForTests } from "@web/../tests/views/graph/graph_test_helpers";

describe.current.tags("desktop");
// On a cold browser (a fresh build) the web client can take 30 to 80 seconds to
// mount: Chrome loads the icon fonts and paints its first frame late, whatever
// the test does. Hoot's 15 s default made the first tests of the suite time out
// before they ran a single assertion; a warm run takes about 4 seconds.
describe.current.timeout(120_000);

defineMailModels();
setupChartJsForTests();

defineActions([
    {
        id: 4242,
        name: "Dashboard",
        tag: "construction_project_dashboard",
        type: "ir.actions.client",
        context: {},
        params: {},
    },
]);

const MONTHS = [
    ["2025-12", "Dec 2025", 182400, 64300, 95000],
    ["2026-01", "Jan 2026", 241900, 51200, 120500],
    ["2026-02", "Feb 2026", 205300, 88400, 140000],
    ["2026-03", "Mar 2026", 312800, 72900, 165250],
    ["2026-04", "Apr 2026", 298100, 95600, 210000],
    ["2026-05", "May 2026", 356700, 101300, 236400],
    ["2026-06", "Jun 2026", 401250, 84100, 254900],
    ["2026-07", "Jul 2026", 389900, 77800, 301200],
    ["2026-08", "Aug 2026", 422600, 112500, 288700],
    ["2026-09", "Sep 2026", 455300, 98700, 312400],
    ["2026-10", "Oct 2026", 398450, 121900, 345800],
    ["2026-11", "Nov 2026", 176200, 40100, 161500],
];

/** A realistic answer of construction.project.dashboard.get_dashboard_data (see the contract). */
function dashboardData() {
    return {
        currency: { symbol: "AED", position: "after", digits: 2 },
        filters: { project_ids: false, date_from: false, date_to: false },
        projects: [
            { id: 14, name: "Al Khan G + 15 - 211" },
            { id: 15, name: "Harbour Villas - 12" },
        ],
        kpis: {
            boq_value: 12450000.0,
            budget_cost: 10200000.0,
            margin_pct: 18.1,
            actual_cost: 9384000.0,
            actual_pct_of_budget: 92.0,
            materials_issued: 4120500.5,
            purchases: 1830200.0,
            subcontract_certified: 3433299.5,
            certified_gross: 3814777.22,
            retention_held: 381477.72,
            consumptions_waiting: 3,
            items_no_rate: 4,
            items_no_material: 7,
            items_over_budget: 2,
        },
        by_work_type: [
            { name: "Concrete Works", boq_value: 4800000.0, budget_cost: 3950000.0, actual_cost: 3610000.0 },
            { name: "Block Works", boq_value: 2100000.0, budget_cost: 1720000.0, actual_cost: 1855000.0 },
            { name: "Painting Works", boq_value: 1650000.0, budget_cost: 1390000.0, actual_cost: 1120400.0 },
            { name: "MEP Works", boq_value: 2900000.0, budget_cost: 2440000.0, actual_cost: 2088600.0 },
            { name: "Finishing Works", boq_value: 1000000.0, budget_cost: 700000.0, actual_cost: 710000.0 },
        ],
        monthly: MONTHS.map(([month, label, materials, purchases, subcontract]) => ({
            month,
            label,
            materials,
            purchases,
            subcontract,
        })),
        top_materials: [
            { product_id: 1, name: "Cement OPC", uom: "Bag", budget: 42000, issued: 35120 },
            { product_id: 2, name: "Steel Rebar 16mm", uom: "Ton", budget: 610, issued: 574.5 },
            { product_id: 3, name: "Hollow Block 20cm", uom: "Units", budget: 98000, issued: 101250 },
            { product_id: 4, name: "Emulsion Paint", uom: "Drum", budget: 880, issued: 412 },
        ],
        over_budget_items: [
            { id: 71, code: "4.2", name: "Block Work 20cm", project: "Al Khan G + 15 - 211", budget: 820000.0, actual: 1012500.0, used_pct: 123.5 },
            { id: 88, code: "7.1", name: "Gypsum Ceiling", project: "Harbour Villas - 12", budget: 150000.0, actual: 163200.0, used_pct: 108.8 },
        ],
        alerts: [
            {
                key: "consumptions_waiting",
                label: "Consumptions waiting for an engineer",
                count: 3,
                level: "warning",
                action: { res_model: "stock.picking", domain: [["construction_engineer_approval", "=", "requested"]], name: "Consumptions waiting" },
            },
            {
                key: "items_no_rate",
                label: "BOQ items without a budget rate",
                count: 4,
                level: "info",
                action: { res_model: "construction.boq.line", domain: [["cost_unit", "=", 0]], name: "Items without a rate" },
            },
            {
                key: "items_over_budget",
                label: "BOQ items over their budget",
                count: 2,
                level: "danger",
                action: { res_model: "construction.boq.line", domain: [["id", "in", [71, 88]]], name: "Items over budget" },
            },
        ],
        drill: {
            boq_value: { res_model: "construction.boq.line", domain: [["boq_id.state", "=", "approved"]], name: "BOQ items" },
            budget_cost: { res_model: "construction.boq.line", domain: [["boq_id.state", "=", "approved"]], name: "BOQ items" },
            actual_cost: { res_model: "construction.boq.cost.report", domain: [], name: "BOQ Cost Control" },
            materials_issued: { res_model: "stock.move", domain: [["state", "=", "done"]], name: "Materials issued" },
            consumptions_waiting: { res_model: "stock.picking", domain: [["construction_engineer_approval", "=", "requested"]], name: "Consumptions waiting" },
            items_over_budget: { res_model: "construction.boq.line", domain: [["id", "in", [71, 88]]], name: "Items over budget" },
        },
    };
}

let serverData;

/** The labels of the series of the chart drawn on that canvas. */
function chartLabels(selector) {
    const chart = window.Chart.getChart(queryOne(selector));
    return chart.data.datasets.map((dataset) => dataset.label);
}

/** How many Chart.js charts are alive on the page. */
function liveCharts() {
    return Object.keys(window.Chart.instances).length;
}

// the server: each test starts from the same answer and may change it before opening
onRpc("construction.project.dashboard", "get_dashboard_data", ({ kwargs }) => {
    expect.step(
        `get_dashboard_data ${JSON.stringify({
            project_ids: kwargs.project_ids,
            date_from: kwargs.date_from,
            date_to: kwargs.date_to,
        })}`
    );
    return serverData;
});

beforeEach(() => {
    serverData = dashboardData();
});

const FIRST_CALL = 'get_dashboard_data {"project_ids":false,"date_from":false,"date_to":false}';

/** Mounts the web client and opens the dashboard the way the menu does: one call, no filter. */
async function openDashboard() {
    await mountWebClient();
    await getService("action").doAction(4242);
    await waitFor(".o_construction_dashboard .o_construction_kpi_grid:not([aria-hidden]), .o_construction_dash_empty");
    await animationFrame();
    expect.verifySteps([FIRST_CALL]);
}

/** Records the act_window actions the dashboard opens instead of opening them. */
function interceptWindowActions() {
    mockService("action", {
        doAction(action, options) {
            if (action && typeof action === "object" && action.type === "ir.actions.act_window") {
                expect.step(`open ${action.res_model}`);
                expect.step(action);
                return;
            }
            return super.doAction(action, options);
        },
    });
}

test("the figures are formatted with the currency, in full in their tooltip", async () => {
    await openDashboard();

    expect(".o_construction_kpi").toHaveCount(8);
    expect(queryAllTexts(".o_construction_kpi .o_construction_kpi_label")).toEqual([
        "BOQ Value",
        "Budgeted Cost",
        "Budgeted Margin",
        "Actual Cost",
        "Materials Issued",
        "Subcontract Certified",
        "Retention Held",
        "Consumptions Waiting",
    ]);
    expect(".o_construction_kpi[data-key=boq_value] .o_construction_kpi_value").toHaveText("12.5M AED");
    expect(".o_construction_kpi[data-key=boq_value] .o_construction_kpi_value").toHaveAttribute(
        "data-tooltip",
        "12,450,000.00\u00a0AED"
    );
    expect(".o_construction_kpi[data-key=retention_held] .o_construction_kpi_value").toHaveText("381.5k AED");
    expect(".o_construction_kpi[data-key=margin_pct] .o_construction_kpi_value").toHaveText("18.1%");
    expect(".o_construction_kpi[data-key=consumptions_waiting] .o_construction_kpi_value").toHaveText("3");
    expect(".o_construction_kpi[data-key=consumptions_waiting]").toHaveClass("o_construction_kpi_warning");

    // the actual cost against the budget: 92% is amber
    expect(".o_construction_kpi[data-key=actual_cost] .o_construction_meter_fill").toHaveClass("o_construction_bg_warning");
    expect(".o_construction_kpi[data-key=actual_cost] .o_construction_kpi_caption").toHaveText("92.0% of the budget");

    // the four charts are drawn
    expect(".o_construction_chart canvas").toHaveCount(4);
    expect(chartLabels(".o_construction_panel_materials canvas")).toEqual(["Budget", "Issued"]);
    expect(chartLabels(".o_construction_panel_budget canvas")).toEqual(["Budgeted cost", "Actual cost"]);
    expect(chartLabels(".o_construction_panel_monthly canvas")).toEqual([
        "Materials",
        "Purchases",
        "Subcontract",
    ]);
});

test("the charts are rebuilt on a reload and destroyed with their panel", async () => {
    await openDashboard();
    expect(liveCharts()).toBe(4);

    await contains(".o_construction_refresh").click();
    await animationFrame();
    expect.verifySteps([FIRST_CALL]);
    expect(liveCharts()).toBe(4);

    // no cost in the twelve months: the monthly chart gives way to a message
    for (const month of serverData.monthly) {
        Object.assign(month, { materials: 0, purchases: 0, subcontract: 0 });
    }
    await contains(".o_construction_refresh").click();
    await animationFrame();
    expect.verifySteps([FIRST_CALL]);
    expect(".o_construction_panel_monthly canvas").toHaveCount(0);
    expect(".o_construction_panel_monthly .o_construction_nodata").toHaveCount(1);
    expect(liveCharts()).toBe(3);
});

test("a figure the server sent no value for shows a dash", async () => {
    Object.assign(serverData.kpis, {
        boq_value: 0.0,
        margin_pct: null,
        actual_pct_of_budget: null,
        retention_held: null,
    });
    await openDashboard();

    expect(".o_construction_kpi[data-key=margin_pct] .o_construction_kpi_value").toHaveText("—");
    expect(".o_construction_kpi[data-key=retention_held] .o_construction_kpi_value").toHaveText("—");
    expect(".o_construction_kpi[data-key=actual_cost] .o_construction_meter").toHaveCount(0);
    expect(".o_construction_kpi[data-key=boq_value] .o_construction_kpi_value").toHaveText("0 AED");
});

test("a figure opens the records behind it, one without records does not", async () => {
    interceptWindowActions();
    await openDashboard();

    expect(".o_construction_kpi[data-key=boq_value]").toHaveClass("o_construction_kpi_clickable");
    await contains(".o_construction_kpi[data-key=boq_value]").click();
    expect.verifySteps([
        "open construction.boq.line",
        {
            type: "ir.actions.act_window",
            name: "BOQ items",
            res_model: "construction.boq.line",
            domain: [["boq_id.state", "=", "approved"]],
            context: {},
            views: [
                [false, "list"],
                [false, "form"],
            ],
            target: "current",
        },
    ]);

    // no drill for the margin: the card is not a button and a click does nothing
    expect(".o_construction_kpi[data-key=margin_pct]").not.toHaveClass("o_construction_kpi_clickable");
    expect(".o_construction_kpi[data-key=margin_pct]").not.toHaveAttribute("role");
    await click(".o_construction_kpi[data-key=margin_pct]");
    await animationFrame();
    expect.verifySteps([]);
});

test("the alerts are listed worst first and open their records", async () => {
    interceptWindowActions();
    await openDashboard();

    expect(".o_construction_alert").toHaveCount(3);
    expect(queryAll(".o_construction_alert").map((el) => el.dataset.key)).toEqual([
        "items_over_budget",
        "consumptions_waiting",
        "items_no_rate",
    ]);
    expect(".o_construction_alert:eq(0)").toHaveClass("o_construction_alert_danger");
    expect(".o_construction_alert:eq(1)").toHaveClass("o_construction_alert_warning");
    expect(".o_construction_alert:eq(2)").toHaveClass("o_construction_alert_info");
    expect(queryAllTexts(".o_construction_alert .o_construction_alert_count")).toEqual(["2", "3", "4"]);
    expect(".o_construction_alerts_total").toHaveText("9");

    await contains(".o_construction_alert[data-key=consumptions_waiting]").click();
    expect.verifySteps([
        "open stock.picking",
        {
            type: "ir.actions.act_window",
            name: "Consumptions waiting",
            res_model: "stock.picking",
            domain: [["construction_engineer_approval", "=", "requested"]],
            context: {},
            views: [
                [false, "list"],
                [false, "form"],
            ],
            target: "current",
        },
    ]);
});

test("an alert shows its help as a tooltip", async () => {
    serverData.alerts = [
        {
            key: "expected_loss",
            label: "Expected loss: 1,000.00",
            count: 1,
            level: "danger",
            help: "Book a provision for foreseeable losses (IAS 37) and review the cost to complete",
            action: { res_model: "project.project", domain: [["id", "in", [1]]], name: "Expected loss" },
        },
    ];
    await openDashboard();
    expect(".o_construction_alert[data-key=expected_loss]").toHaveAttribute(
        "title",
        "Book a provision for foreseeable losses (IAS 37) and review the cost to complete"
    );
    expect(".o_construction_alert[data-key=expected_loss] .o_construction_alert_label").toHaveText(
        "Expected loss: 1,000.00"
    );
});

test("no alert: the panel says nothing needs attention", async () => {
    serverData.alerts = [];
    await openDashboard();
    expect(".o_construction_alert").toHaveCount(0);
    expect(".o_construction_alerts .o_construction_alerts_clear").toHaveCount(1);
});

test("no project: an empty state instead of the figures", async () => {
    Object.assign(serverData, {
        projects: [],
        by_work_type: [],
        monthly: [],
        top_materials: [],
        over_budget_items: [],
        alerts: [],
        drill: {},
    });
    await openDashboard();
    expect(".o_construction_dash_empty").toHaveCount(1);
    expect(".o_construction_kpi").toHaveCount(0);
    expect(".o_construction_chart").toHaveCount(0);
});

test("in a right-to-left language the charts and arrows are mirrored", async () => {
    defineParams({ lang_parameters: { direction: "rtl" } });
    await openDashboard();

    const budget = window.Chart.getChart(queryOne(".o_construction_panel_budget canvas"));
    expect(budget.options.scales.x.reverse).toBe(true);
    expect(budget.options.scales.y.position).toBe("right");
    expect(budget.options.plugins.legend.rtl).toBe(true);
    const monthly = window.Chart.getChart(queryOne(".o_construction_panel_monthly canvas"));
    expect(monthly.options.scales.x.reverse).toBe(true);
    expect(monthly.options.scales.y.position).toBe("right");
    expect(".o_construction_alert .o_construction_alert_chevron.fa-angle-left").toHaveCount(3);
});

test("choosing a project and a period calls the server again", async () => {
    await openDashboard();
    expect(".o_construction_project_toggle").toHaveText("All projects");

    await contains(".o_construction_project_toggle").click();
    await contains(".o_construction_project_item[data-id='15']").click();
    await animationFrame();
    expect.verifySteps([
        'get_dashboard_data {"project_ids":[15],"date_from":false,"date_to":false}',
    ]);
    expect(".o_construction_project_toggle").toHaveText("Harbour Villas - 12");

    // back to every project
    await contains(".o_construction_project_all").click();
    await animationFrame();
    expect.verifySteps([FIRST_CALL]);
    expect(".o_construction_project_toggle").toHaveText("All projects");

    // a period: this month, up to today
    const today = luxon.DateTime.local();
    await contains(".o_construction_period_toggle").click();
    await contains(".o_construction_period_this_month").click();
    await animationFrame();
    expect.verifySteps([
        `get_dashboard_data ${JSON.stringify({
            project_ids: false,
            date_from: today.startOf("month").toISODate(),
            date_to: today.toISODate(),
        })}`,
    ]);
    expect(".o_construction_reset").toHaveCount(1);

    // clearing the filters goes back to every project and every date
    await contains(".o_construction_reset").click();
    await animationFrame();
    expect.verifySteps([FIRST_CALL]);
    expect(".o_construction_reset").toHaveCount(0);
});

/** The earned value block the server adds when the projects have approved measurements. */
function addEarnedValue(overrides = {}) {
    Object.assign(serverData.kpis, {
        earned_value: 3150000.0,
        planned_value: 3500000.0,
        progress_pct: 25.3,
        cpi: 1.12,
        spi: 0.9,
        evm_basis: "cost",
        earned_value_selling: 3400000.0,
        bac: 10200000.0,
        eac: 9107142.86,
        margin_to_date: 2300000.0,
        ...overrides,
    });
    serverData.drill.earned_value = {
        res_model: "construction.progress.line",
        domain: [["state", "=", "approved"]],
        name: "Earned Value",
    };
    serverData.drill.planned_value = {
        res_model: "construction.programme.activity",
        domain: [["state", "=", "baseline"]],
        name: "Planned Value",
    };
    serverData.s_curve = MONTHS.map(([month, label], index) => ({
        month,
        label,
        planned: 300000 * (index + 1),
        earned: 250000 * (index + 1),
        actual: 220000 * (index + 1),
    }));
}

test("no measurement: no earned value cards and no S-curve", async () => {
    await openDashboard();
    expect(".o_construction_evm").toHaveCount(0);
    expect(".o_construction_panel_scurve").toHaveCount(0);
    expect(".o_construction_chart canvas").toHaveCount(4);
});

test("earned value, CPI and SPI are cards with a tone and a help text", async () => {
    addEarnedValue();
    await openDashboard();

    expect(".o_construction_evm .o_construction_kpi").toHaveCount(5);
    expect(queryAllTexts(".o_construction_evm .o_construction_kpi .o_construction_kpi_label")).toEqual([
        "Earned Value",
        "CPI",
        "SPI",
        "EAC",
        "Margin to Date",
    ]);
    expect(".o_construction_kpi[data-key=earned_value] .o_construction_kpi_value").toHaveText("3.2M AED");
    expect(".o_construction_kpi[data-key=earned_value] .o_construction_kpi_caption").toHaveText(
        "25.3% of the BOQ value"
    );
    // CPI 1.12: good; SPI 0.90: amber
    expect(".o_construction_kpi[data-key=cpi] .o_construction_kpi_value").toHaveText("1.12");
    expect(".o_construction_kpi[data-key=cpi]").toHaveClass("o_construction_kpi_success");
    expect(".o_construction_kpi[data-key=spi] .o_construction_kpi_value").toHaveText("0.90");
    expect(".o_construction_kpi[data-key=spi]").toHaveClass("o_construction_kpi_warning");
    expect(".o_construction_kpi[data-key=spi] .o_construction_kpi_caption").toHaveText("Behind the programme");
    // every card says what it means
    expect(".o_construction_evm .o_construction_kpi_help").toHaveCount(5);
    expect(".o_construction_kpi[data-key=cpi] .o_construction_kpi_help").toHaveAttribute(
        "data-tooltip",
        /Cost Performance Index/
    );
});

test("a CPI under 0.9 is red, and an index that cannot be worked out is a dash", async () => {
    addEarnedValue({ cpi: 0.62, spi: null });
    await openDashboard();
    expect(".o_construction_kpi[data-key=cpi]").toHaveClass("o_construction_kpi_danger");
    expect(".o_construction_kpi[data-key=cpi] .o_construction_kpi_caption").toHaveText(
        "Work costs more than it is worth"
    );
    expect(".o_construction_kpi[data-key=spi] .o_construction_kpi_value").toHaveText("—");
    expect(".o_construction_kpi[data-key=spi]").not.toHaveClass("o_construction_kpi_danger");
    expect(".o_construction_kpi[data-key=spi]").not.toHaveClass("o_construction_kpi_warning");
    expect(".o_construction_kpi[data-key=spi] .o_construction_kpi_caption").toHaveText("No baseline programme");
});

test("the earned value and SPI cards open the records behind them", async () => {
    addEarnedValue();
    interceptWindowActions();
    await openDashboard();

    await contains(".o_construction_kpi[data-key=earned_value]").click();
    await contains(".o_construction_kpi[data-key=spi]").click();
    const act = (name, resModel, domain) => ({
        type: "ir.actions.act_window",
        name,
        res_model: resModel,
        domain,
        context: {},
        views: [
            [false, "list"],
            [false, "form"],
        ],
        target: "current",
    });
    expect.verifySteps([
        "open construction.progress.line",
        act("Earned Value", "construction.progress.line", [["state", "=", "approved"]]),
        "open construction.programme.activity",
        act("Planned Value", "construction.programme.activity", [["state", "=", "baseline"]]),
    ]);
    // the CPI has no records of its own
    expect(".o_construction_kpi[data-key=cpi]").not.toHaveClass("o_construction_kpi_clickable");
});

test("the S-curve draws planned, earned and actual, cumulative", async () => {
    addEarnedValue();
    await openDashboard();

    expect(".o_construction_chart canvas").toHaveCount(5);
    expect(chartLabels(".o_construction_panel_scurve canvas")).toEqual([
        "Planned Value",
        "Earned Value",
        "Actual Cost",
    ]);
    const chart = window.Chart.getChart(queryOne(".o_construction_panel_scurve canvas"));
    expect(chart.config.type).toBe("line");
    expect(chart.data.labels).toHaveLength(12);
    expect(chart.data.datasets[1].data.at(-1)).toBe(3000000);
});

test("without a baseline programme the S-curve leaves the planned line out", async () => {
    addEarnedValue({ planned_value: null, spi: null });
    for (const point of serverData.s_curve) {
        point.planned = null;
    }
    await openDashboard();
    expect(chartLabels(".o_construction_panel_scurve canvas")).toEqual(["Earned Value", "Actual Cost"]);
});

test("an S-curve of zeros gives way to a message", async () => {
    addEarnedValue({ earned_value: 0, cpi: null, spi: null, progress_pct: 0 });
    for (const point of serverData.s_curve) {
        Object.assign(point, { planned: null, earned: 0, actual: 0 });
    }
    await openDashboard();
    expect(".o_construction_panel_scurve canvas").toHaveCount(0);
    expect(".o_construction_panel_scurve .o_construction_nodata").toHaveCount(1);
});

test("in a right-to-left language the S-curve months run from the right", async () => {
    addEarnedValue();
    defineParams({ lang_parameters: { direction: "rtl" } });
    await openDashboard();
    const chart = window.Chart.getChart(queryOne(".o_construction_panel_scurve canvas"));
    expect(chart.options.scales.x.reverse).toBe(true);
    expect(chart.options.scales.y.position).toBe("right");
});

test("the monthly chart adds a Labour series when the server sends it", async () => {
    serverData.monthly.forEach((month, index) => {
        month.labour = 10000 * (index + 1);
    });
    await openDashboard();
    expect(chartLabels(".o_construction_panel_monthly canvas")).toEqual([
        "Materials",
        "Purchases",
        "Subcontract",
        "Labour",
    ]);
    const chart = window.Chart.getChart(queryOne(".o_construction_panel_monthly canvas"));
    const labour = chart.data.datasets[3];
    expect(labour.data).toHaveLength(12);
    expect(labour.data.at(-1)).toBe(120000);
    // its own colour, and the rounded top of the stack
    const colours = chart.data.datasets.map((dataset) => dataset.backgroundColor);
    expect(new Set(colours).size).toBe(4);
    expect(labour.borderRadius).toBe(4);
    expect(chart.data.datasets[2].borderRadius).toBe(0);
    // in the legend and in the tooltip's total
    const labels = chart.options.plugins.legend.labels;
    expect(labels.usePointStyle).toBe(true);
    const footer = chart.options.plugins.tooltip.callbacks.footer([
        { raw: 1000 },
        { raw: 200 },
        { raw: 30 },
        { raw: 4 },
    ]);
    expect(footer).toMatch(/1,234\.00/);
});

test("labour alone is enough to draw the monthly chart", async () => {
    for (const month of serverData.monthly) {
        Object.assign(month, { materials: 0, purchases: 0, subcontract: 0, labour: 5000 });
    }
    await openDashboard();
    expect(".o_construction_panel_monthly canvas").toHaveCount(1);
    expect(".o_construction_panel_monthly .o_construction_nodata").toHaveCount(0);
});

test("a month with no payroll entry has its labour bar hatched and says so", async () => {
    serverData.monthly.forEach((month, index) => {
        month.labour = 10000 * (index + 1);
        // the month being worked: it has no payroll entry yet
        month.labour_estimated = index === 11;
    });
    await openDashboard();
    const chart = window.Chart.getChart(queryOne(".o_construction_panel_monthly canvas"));
    const labour = chart.data.datasets[3];
    expect(labour.label).toBe("Labour");
    // a paid month in the series colour, the estimated one hatched
    expect(labour.backgroundColor).toHaveLength(12);
    expect(typeof labour.backgroundColor[0]).toBe("string");
    expect(labour.backgroundColor[10]).toBe(labour.backgroundColor[0]);
    expect(labour.backgroundColor[11] instanceof CanvasPattern).toBe(true);
    expect(labour.hoverBackgroundColor[11]).toBe(labour.backgroundColor[11]);
    // the tooltip of the estimated month says where its figure comes from
    const label = chart.options.plugins.tooltip.callbacks.label;
    const estimated = label({ dataset: labour, dataIndex: 11, raw: 120000 });
    expect(estimated).toHaveLength(2);
    expect(estimated[0]).toMatch(/Labour: 120,000\.00/);
    expect(estimated[1]).toMatch(/estimated from timesheets — no payroll entry yet/);
    expect(label({ dataset: labour, dataIndex: 10, raw: 110000 })).not.toMatch(/estimated/);
    expect(label({ dataset: chart.data.datasets[0], dataIndex: 11, raw: 5 })).not.toMatch(
        /estimated/
    );
    // and the panel says what a hatched bar is
    expect(".o_construction_panel_monthly .o_construction_panel_note").toHaveText(
        "Hatched labour: estimated from timesheets, no payroll entry yet"
    );
});

test("without an estimated month the labour bars are plain and there is no note", async () => {
    serverData.monthly.forEach((month, index) => {
        month.labour = 10000 * (index + 1);
        month.labour_estimated = false;
    });
    await openDashboard();
    const chart = window.Chart.getChart(queryOne(".o_construction_panel_monthly canvas"));
    expect(typeof chart.data.datasets[3].backgroundColor).toBe("string");
    expect(".o_construction_panel_monthly .o_construction_panel_note").toHaveCount(0);
});

test("the cards say what each cost includes", async () => {
    addEarnedValue({ labour_state: "ok" });
    await openDashboard();
    expect(".o_construction_kpi[data-key=actual_cost] .o_construction_kpi_help").toHaveAttribute(
        "data-tooltip",
        /Labour is not included/
    );
    // labour is the payroll booked, draft or posted; the months without one estimated
    for (const key of ["cpi", "eac", "margin_to_date"]) {
        expect(`.o_construction_kpi[data-key=${key}] .o_construction_kpi_help`).toHaveAttribute(
            "data-tooltip",
            /and labour: the payroll booked on the project, draft or posted; months with no payroll entry yet are estimated from timesheets/
        );
    }
    expect(".o_construction_panel_scurve .o_construction_panel_sub").toHaveText(
        /Labour is the payroll booked on the project, draft or posted; months with no payroll entry yet are estimated from timesheets/
    );
});

test("without timesheets the CPI help says labour is not counted", async () => {
    addEarnedValue({ labour_state: "absent" });
    await openDashboard();
    expect(".o_construction_kpi[data-key=cpi] .o_construction_kpi_help").toHaveAttribute(
        "data-tooltip",
        /Labour is not counted: there are no timesheets/
    );
});

test("a user who may not read hourly costs gets no CPI and is told why", async () => {
    addEarnedValue({ labour_state: "denied", cpi: null });
    await openDashboard();
    expect(".o_construction_kpi[data-key=cpi] .o_construction_kpi_value").toHaveText("—");
    expect(".o_construction_kpi[data-key=cpi] .o_construction_kpi_caption").toHaveText(
        "Needs the right to read labour costs"
    );
});

test("the earned value cards are on the cost basis, the percentage on what is billed", async () => {
    addEarnedValue();
    await openDashboard();
    // EV is the budget cost of the work done; the % is the billed value over the BOQ
    expect(".o_construction_kpi[data-key=earned_value] .o_construction_kpi_help").toHaveAttribute(
        "data-tooltip",
        /budget cost of the work measured/
    );
    expect(".o_construction_kpi[data-key=earned_value] .o_construction_kpi_help").toHaveAttribute(
        "data-tooltip",
        /what the measurements bill over the BOQ value: what the client sees/
    );
});

test("the EAC card shows the expected result and the margin to date its sign", async () => {
    addEarnedValue();
    await openDashboard();
    expect(".o_construction_kpi[data-key=eac] .o_construction_kpi_value").toHaveText("9.1M AED");
    expect(".o_construction_kpi[data-key=eac] .o_construction_kpi_caption").toHaveText(
        "Expected result: 3.3M AED"
    );
    expect(".o_construction_kpi[data-key=eac]").not.toHaveClass("o_construction_kpi_danger");
    expect(".o_construction_kpi[data-key=eac] .o_construction_kpi_help").toHaveAttribute(
        "data-tooltip",
        /Expected result at completion = contract value \(BOQ value\) - EAC/
    );
    expect(".o_construction_kpi[data-key=margin_to_date] .o_construction_kpi_value").toHaveText("2.3M AED");
    expect(".o_construction_kpi[data-key=margin_to_date] .o_construction_kpi_caption").toHaveText(
        "3.4M AED billed so far"
    );
});

test("an EAC above the contract value and a negative margin to date are red", async () => {
    addEarnedValue({ cpi: 0.8, eac: 13000000.0, margin_to_date: -150000.0 });
    await openDashboard();
    expect(".o_construction_kpi[data-key=eac]").toHaveClass("o_construction_kpi_danger");
    expect(".o_construction_kpi[data-key=eac] .o_construction_kpi_caption").toHaveText(
        "Expected result: -550k AED"
    );
    expect(".o_construction_kpi[data-key=margin_to_date]").toHaveClass("o_construction_kpi_danger");
});

test("without a cost index the EAC and the CPI are dashes, with the reason", async () => {
    addEarnedValue({
        evm_basis: "selling",
        cpi: null,
        eac: null,
        bac: null,
        margin_to_date: null,
        labour_state: "denied",
    });
    await openDashboard();
    for (const key of ["cpi", "eac", "margin_to_date"]) {
        expect(`.o_construction_kpi[data-key=${key}] .o_construction_kpi_value`).toHaveText("—");
    }
    expect(".o_construction_kpi[data-key=cpi] .o_construction_kpi_caption").toHaveText(
        "Needs the right to read labour costs"
    );
    expect(".o_construction_kpi[data-key=eac] .o_construction_kpi_caption").toHaveText("No cost index yet");
    expect(".o_construction_kpi[data-key=earned_value] .o_construction_kpi_help").toHaveAttribute(
        "data-tooltip",
        /selling rates of the bill of quantities/
    );
});

test("with no budget the CPI says there is nothing to compare with", async () => {
    addEarnedValue({ evm_basis: "selling", cpi: null, eac: null, bac: null });
    await openDashboard();
    expect(".o_construction_kpi[data-key=cpi] .o_construction_kpi_caption").toHaveText(
        "No budget to compare with"
    );
});
