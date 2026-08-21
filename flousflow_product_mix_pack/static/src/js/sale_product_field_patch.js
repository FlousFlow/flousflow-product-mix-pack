import { SaleOrderLineProductField, saleOrderLineProductField } from "@sale/js/sale_product_field";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { MixConfiguratorDialog } from "./mix_configurator_dialog";

patch(SaleOrderLineProductField.prototype, {
    get isMixProduct() {
        return !!this.props.record.data.is_mix_product || !!this.props.record.data.mix_batch_id;
    },

    get hasConfigurationButton() {
        // Native condition inlined (isConfigurableTemplate || isCombo) to avoid
        // relying on `super` inside a getter (patched getters don't bind super).
        return this.isConfigurableTemplate || this.isCombo || this.isMixProduct;
    },

    get configurationButtonHelp() {
        return this.isMixProduct ? _t("Edit Mix") : _t("Edit Configuration");
    },

    async _onProductTemplateUpdate() {
        if (this.props.record.data.is_mix_product) {
            return this._openMixConfigurator(false);
        }
        return super._onProductTemplateUpdate(...arguments);
    },

    async onEditConfiguration() {
        if (this.isMixProduct) {
            return this._openMixConfigurator(true);
        }
        return super.onEditConfiguration(...arguments);
    },

    async _openMixConfigurator(edit = false) {
        const record = this.props.record;
        const root = record.model.root;
        // Raw ORM service: survives the field-widget being destroyed when the
        // order form reloads after `root.save()` (the `useService("orm")`
        // proxy would reject with "Component is destroyed").
        const orm = this.env.services.orm;
        const lineData = record.data;
        let templateId = lineData.product_template_id?.id;
        let mixBatchId = lineData.mix_batch_id?.id || false;
        let currentLines = [];

        if (mixBatchId) {
            const data = await orm.call("sale.order", "action_get_mix_data", [root.resId, mixBatchId]);
            templateId = data.product_template_id;
            currentLines = data.lines;
        }

        const [attributesData, templates] = await Promise.all([
            orm.call("product.template", "get_mix_attributes_data", [templateId]),
            orm.read("product.template", [templateId], ["display_name"]),
        ]);
        const productName = templates[0]?.display_name || "";

        this.dialog.add(MixConfiguratorDialog, {
            productName,
            attributes: attributesData.attributes,
            quantityRule: attributesData.quantity_rule,
            templateId,
            locationId: false,
            lines: currentLines,
            edit,
            save: async (lines) => {
                if (!lines.length) {
                    if (mixBatchId) {
                        const saved = await root.save();
                        if (!saved) {
                            return;
                        }
                        await orm.call("sale.order", "action_update_mix", [root.resId, mixBatchId, []]);
                        await root.load();
                    } else {
                        root.data.order_line.delete(record);
                    }
                    return;
                }
                // A NEW mix is selected on a placeholder line that only has a
                // product template (no product, no description). That line is
                // invalid (its required `name` is empty), so drop it from the
                // in-memory order BEFORE saving — the server will create the
                // real section + variant lines via action_add_mix.
                if (!mixBatchId) {
                    root.data.order_line.delete(record);
                }
                const saved = await root.save();
                if (!saved) {
                    return;
                }
                if (mixBatchId) {
                    await orm.call("sale.order", "action_update_mix", [root.resId, mixBatchId, lines]);
                } else {
                    await orm.call("sale.order", "action_add_mix", [root.resId, templateId, lines]);
                }
                await root.load();
            },
            discard: () => {
                if (!mixBatchId) {
                    root.data.order_line.delete(record);
                }
            },
        });
    },
});

Object.assign(saleOrderLineProductField, {
    fieldDependencies: [
        ...saleOrderLineProductField.fieldDependencies,
        { name: "is_mix_product", type: "boolean" },
        { name: "mix_batch_id", type: "many2one", relation: "product.mix.batch" },
    ],
});
