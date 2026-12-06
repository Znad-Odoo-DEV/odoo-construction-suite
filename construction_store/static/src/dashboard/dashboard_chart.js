import { Component, onWillStart, signal, t, useProps } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { useLayoutEffect } from "@web/owl2/utils";
import { readChartTheme } from "./chart_configs";

/**
 * One Chart.js chart of the dashboard.
 *
 * Chart.js is not in the backend bundle: Odoo loads it on demand with the
 * `web.chartjs_lib` bundle, as its own graph view does. The chart is built when
 * the dashboard's data changes (`data` is replaced on every load, never mutated)
 * and destroyed before it is built again and when the component goes away, so
 * no canvas or listener outlives it.
 */
export class DashboardChart extends Component {
    static template = "construction_store.DashboardChart";
    props = useProps({
        data: t.object(),
        build: t.function(),
        height: t.number().optional(280),
        label: t.string().optional(),
        slots: t.object().optional(),
    });
    rootRef = signal.ref();
    canvasRef = signal.ref();

    setup() {
        this.chart = null;
        onWillStart(() => loadBundle("web.chartjs_lib"));
        useLayoutEffect(
            () => {
                this.renderChart();
                return () => this.destroyChart();
            },
            () => [this.props.data, this.props.height]
        );
    }

    renderChart() {
        this.destroyChart();
        const theme = readChartTheme(this.rootRef());
        const config = this.props.build(this.props.data, theme);
        this.chart = new window.Chart(this.canvasRef(), config);
    }

    destroyChart() {
        if (this.chart) {
            this.chart.destroy();
            this.chart = null;
        }
    }
}
