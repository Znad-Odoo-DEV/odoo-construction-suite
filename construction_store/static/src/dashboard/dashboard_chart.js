import { Component, onWillStart, useEffect, useRef } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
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
    static props = {
        data: Object,
        build: Function,
        height: { type: Number, optional: true },
        label: { type: String, optional: true },
        slots: { type: Object, optional: true },
    };
    static defaultProps = {
        height: 280,
    };

    setup() {
        this.rootRef = useRef("root");
        this.canvasRef = useRef("canvas");
        this.chart = null;
        onWillStart(() => loadBundle("web.chartjs_lib"));
        useEffect(
            () => {
                this.renderChart();
                return () => this.destroyChart();
            },
            () => [this.props.data, this.props.height]
        );
    }

    renderChart() {
        this.destroyChart();
        const theme = readChartTheme(this.rootRef.el);
        const config = this.props.build(this.props.data, theme);
        this.chart = new window.Chart(this.canvasRef.el, config);
    }

    destroyChart() {
        if (this.chart) {
            this.chart.destroy();
            this.chart = null;
        }
    }
}
