import { Component, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";

export class MixConfiguratorDialog extends Component {
    static components = { Dialog };
    static template = "flousflow_product_mix_pack.MixConfiguratorDialog";
    static props = {
        productName: { type: String },
        attributes: { type: Array },
        quantityRule: { type: Object, optional: true },
        templateId: { type: Number },
        locationId: { type: [Number, Boolean], optional: true },
        lines: { type: Array },
        edit: { type: Boolean, optional: true },
        save: { type: Function },
        discard: { type: Function },
        close: { type: Function },
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            selectedValues: {},   // attribute_id -> value_id
            resolvedVariant: null,
            quantity: 1,
            selected: [],         // {product_id, display_name, free_qty, quantity}
        });
        onWillStart(async () => {
            const ids = (this.props.lines || [])
                .map((line) => line.product_id)
                .filter(Boolean);
            if (!ids.length) {
                return;
            }
            const variants = await this.orm.read(
                "product.product", ids, ["display_name", "free_qty"],
            );
            const byId = {};
            for (const variant of variants) {
                byId[variant.id] = variant;
            }
            this.state.selected = (this.props.lines || []).map((line) => ({
                product_id: line.product_id,
                display_name: byId[line.product_id]?.display_name || "",
                free_qty: byId[line.product_id]?.free_qty || 0,
                quantity: line.quantity,
            }));
        });
    }

    // ------------------------------------------------------------------
    // Derived data
    // ------------------------------------------------------------------

    get variantAttributes() {
        return (this.props.attributes || []).filter(
            (attribute) => attribute.create_variant !== "no_variant",
        );
    }

    get selectedValueIds() {
        return this.variantAttributes
            .map((attribute) => this.state.selectedValues[attribute.id])
            .filter(Boolean);
    }

    get isComplete() {
        return (
            this.variantAttributes.length > 0 &&
            this.selectedValueIds.length === this.variantAttributes.length
        );
    }

    get lines() {
        return this.state.selected.map((item) => ({
            product_id: item.product_id,
            quantity: item.quantity,
        }));
    }

    get total() {
        return this.state.selected.reduce((sum, item) => sum + item.quantity, 0);
    }

    get ruleText() {
        const rule = this.props.quantityRule || {};
        switch (rule.rule) {
            case "exact":
                return `Exact Qty: ${rule.exact_qty}`;
            case "min":
                return `Min Qty: ${rule.min_qty}`;
            case "max":
                return `Max Qty: ${rule.max_qty}`;
            case "min_max":
                return `Min-Max Qty: ${rule.min_qty} - ${rule.max_qty}`;
            case "multiple":
                return `Multiple Of: ${rule.multiple_qty}`;
            default:
                return "Free quantity";
        }
    }

    get hasRule() {
        const rule = this.props.quantityRule || {};
        return !!rule.rule && rule.rule !== "free";
    }

    get ruleMatched() {
        const rule = this.props.quantityRule || {};
        const total = this.total;
        const eps = 1e-6;
        switch (rule.rule) {
            case "exact":
                return Math.abs(total - rule.exact_qty) < eps;
            case "min":
                return total + eps >= rule.min_qty;
            case "max":
                return total - eps <= rule.max_qty;
            case "min_max":
                return total + eps >= rule.min_qty && total - eps <= rule.max_qty;
            case "multiple": {
                if (!rule.multiple_qty) {
                    return true;
                }
                const mod = total % rule.multiple_qty;
                return Math.abs(mod) < eps || Math.abs(mod - rule.multiple_qty) < eps;
            }
            default:
                return true;
        }
    }

    get warnings() {
        const warnings = [];
        const rule = this.props.quantityRule || {};
        if (rule.rule && rule.rule !== "free" && !this.ruleMatched) {
            warnings.push(`Quantity rule not satisfied (${this.ruleText}).`);
        }
        for (const item of this.state.selected) {
            if (item.quantity > item.free_qty) {
                warnings.push(`${item.display_name}: only ${item.free_qty} available.`);
            }
        }
        return warnings;
    }

    // ------------------------------------------------------------------
    // Actions
    // ------------------------------------------------------------------

    async onAttributeChange(attributeId, ev) {
        this.state.selectedValues[attributeId] = parseInt(ev.target.value, 10) || 0;
        await this._resolve();
    }

    async _resolve() {
        if (!this.isComplete) {
            this.state.resolvedVariant = null;
            return;
        }
        this.state.resolvedVariant = await this.orm.call(
            "product.template",
            "resolve_mix_variant",
            [
                this.props.templateId,
                this.selectedValueIds,
                this.props.locationId || false,
            ],
        );
    }

    onQuantityInput(ev) {
        this.state.quantity = parseFloat(ev.target.value) || 0;
    }

    onAddToMix() {
        const variant = this.state.resolvedVariant;
        if (!variant || this.state.quantity <= 0) {
            return;
        }
        const existing = this.state.selected.find((item) => item.product_id === variant.id);
        if (existing) {
            existing.quantity += this.state.quantity;
        } else {
            this.state.selected.push({
                product_id: variant.id,
                display_name: variant.display_name,
                free_qty: variant.free_qty,
                quantity: this.state.quantity,
            });
        }
        // Reset the picker for the next variant.
        this.state.selectedValues = {};
        this.state.resolvedVariant = null;
        this.state.quantity = 1;
    }

    onRemove(productId) {
        this.state.selected = this.state.selected.filter((item) => item.product_id !== productId);
    }

    onSelectedQuantity(productId, ev) {
        const item = this.state.selected.find((entry) => entry.product_id === productId);
        if (item) {
            item.quantity = parseFloat(ev.target.value) || 0;
        }
    }

    async onConfirm() {
        await this.props.save(this.lines);
        this.props.close();
    }

    onDiscard() {
        if (!this.props.edit) {
            this.props.discard();
        }
        this.props.close();
    }
}
