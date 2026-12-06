import { Component } from "@odoo/owl";

/**
 * One figure of the dashboard: a big number, what it is, a line of context and
 * an icon. A card that has records behind it opens them (click or Enter).
 */
export class KpiCard extends Component {
    static template = "construction_store.KpiCard";
    static props = {
        card: {
            type: Object,
            shape: {
                key: String,
                label: String,
                icon: String,
                display: String,
                tooltip: { type: String, optional: true },
                caption: { type: String, optional: true },
                note: { type: String, optional: true },
                tone: { type: String, optional: true },
                meter: { type: Object, optional: true },
                help: { type: String, optional: true },
            },
        },
        clickable: { type: Boolean, optional: true },
        onOpen: { type: Function, optional: true },
    };

    get className() {
        const classes = ["o_construction_kpi"];
        if (this.isClickable) {
            classes.push("o_construction_kpi_clickable");
        }
        if (this.props.card.tone) {
            classes.push(`o_construction_kpi_${this.props.card.tone}`);
        }
        return classes.join(" ");
    }

    get isClickable() {
        return Boolean(this.props.clickable && this.props.onOpen);
    }

    open() {
        if (this.isClickable) {
            this.props.onOpen(this.props.card.key);
        }
    }

    onKeydown(ev) {
        if (this.isClickable && (ev.key === "Enter" || ev.key === " ")) {
            ev.preventDefault();
            this.open();
        }
    }
}
