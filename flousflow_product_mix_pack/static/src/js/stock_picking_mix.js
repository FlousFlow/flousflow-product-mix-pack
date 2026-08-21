import { Component, onMounted, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { MixConfiguratorDialog } from "./mix_configurator_dialog";

class PickingTemplateDialog extends Component {
    static components = { Dialog };
    static template = "flousflow_product_mix_pack.PickingTemplateDialog";
    static props = {
        templates: { type: Array },
        onSelect: { type: Function },
        onCancel: { type: Function },
        close: { type: Function },
    };

    setup() {
        this.state = useState({ templateId: 0 });
    }

    onTemplateChange(ev) {
        this.state.templateId = parseInt(ev.target.value, 10) || 0;
    }

    onConfirm() {
        if (this.state.templateId) {
            this.props.onSelect(this.state.templateId);
        } else {
            this.props.onCancel();
        }
        this.props.close();
    }

    onDiscard() {
        this.props.onCancel();
        this.props.close();
    }
}

export class PickingMixAction extends Component {
    static template = "flousflow_product_mix_pack.PickingMixAction";

    setup() {
        this.dialog = useService("dialog");
        this.orm = useService("orm");
        onMounted(() => this._run());
    }

    async _run() {
        const context = (this.props.action && this.props.action.context) || {};
        const pickingId = context.picking_id;
        const locationId = context.location_id;
        const mixBatchId = context.mix_batch_id || false;

        if (mixBatchId) {
            // Edit an existing mix.
            const data = await this.orm.call("stock.picking", "action_get_mix_data", [pickingId, mixBatchId]);
            const attributesData = await this.orm.call(
                "product.template", "get_mix_attributes_data",
                [data.product_template_id],
            );
            const templates = await this.orm.read(
                "product.template", [data.product_template_id], ["display_name"],
            );
            await this._openMix({
                pickingId,
                mixBatchId,
                templateId: data.product_template_id,
                locationId,
                productName: templates[0]?.display_name || "",
                attributes: attributesData.attributes,
                quantityRule: attributesData.quantity_rule,
                lines: data.lines,
                edit: true,
            });
        } else {
            // Add a new mix: select a template first.
            const templates = await this.orm.searchRead(
                "product.template", [["mix_enabled", "=", true]], ["display_name"],
            );
            if (!templates.length) {
                window.history.back();
                return;
            }
            const templateId = await this._selectTemplate(templates);
            if (!templateId) {
                window.history.back();
                return;
            }
            const attributesData = await this.orm.call(
                "product.template", "get_mix_attributes_data",
                [templateId],
            );
            const tmpl = templates.find((t) => t.id === templateId);
            await this._openMix({
                pickingId,
                mixBatchId: false,
                templateId,
                locationId,
                productName: tmpl?.display_name || "",
                attributes: attributesData.attributes,
                quantityRule: attributesData.quantity_rule,
                lines: [],
                edit: false,
            });
        }
        window.history.back();
    }

    _selectTemplate(templates) {
        return new Promise((resolve) => {
            this.dialog.add(PickingTemplateDialog, {
                templates,
                onSelect: (id) => resolve(id),
                onCancel: () => resolve(false),
                close: () => {},
            });
        });
    }

    _openMix({ pickingId, mixBatchId, templateId, locationId, productName, attributes, quantityRule, lines, edit }) {
        return new Promise((resolve) => {
            this.dialog.add(MixConfiguratorDialog, {
                productName,
                attributes,
                quantityRule,
                templateId,
                locationId,
                lines,
                edit,
                save: async (newLines) => {
                    if (!newLines.length) {
                        if (mixBatchId) {
                            await this.orm.call(
                                "stock.picking", "action_update_mix",
                                [pickingId, mixBatchId, []],
                            );
                        }
                        resolve();
                        return;
                    }
                    if (mixBatchId) {
                        await this.orm.call(
                            "stock.picking", "action_update_mix",
                            [pickingId, mixBatchId, newLines],
                        );
                    } else {
                        await this.orm.call(
                            "stock.picking", "action_add_mix",
                            [pickingId, templateId, newLines],
                        );
                    }
                    resolve();
                },
                discard: () => resolve(),
            });
        });
    }
}

registry.category("actions").add("flousflow_product_mix_pack.picking_mix", PickingMixAction);
