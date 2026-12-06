import { Component, t, useProps } from "@odoo/owl";

/**
 * One figure of the dashboard: a big number, what it is, a line of context and
 * an icon. A card that has records behind it opens them (click or Enter).
 */
export class KpiCard extends Component {
    static template = "construction_store.KpiCard";
    props = useProps({
        card: t.object({
            key: t.string(),
            label: t.string(),
            icon: t.string(),
            display: t.string(),
            tooltip: t.string().optional(),
            caption: t.string().optional(),
            note: t.string().optional(),
            tone: t.string().optional(),
            meter: t.object().optional(),
            help: t.string().optional(),
        }),
        clickable: t.boolean().optional(),
        onOpen: t.function().optional(),
    });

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
