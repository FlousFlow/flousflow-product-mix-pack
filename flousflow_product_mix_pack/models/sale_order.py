from odoo import _, api, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _check_mix_editable(self):
        for order in self:
            if order.state not in ('draft', 'sent'):
                raise UserError(_(
                    "You cannot add or edit a variant mix on a sales order in state '%(state)s'.",
                    state=dict(order._fields['state'].selection).get(order.state, order.state),
                ))

    def action_add_mix(self, product_tmpl_id, line_values, sale_order_line_id=False):
        """Service layer entry point (new mix).

        Creates the `product.mix.batch`, syncs its lines, validates the mix and
        then creates the grouped `sale.order.line` records atomically.

        :param product_tmpl_id: id of the `product.template` (mix_enabled).
        :param line_values: list of ``{'product_id': int, 'quantity': float}``.
        :param sale_order_line_id: optional placeholder line to remove.
        """
        self.ensure_one()
        self._check_mix_editable()
        template = self.env['product.template'].browse(product_tmpl_id)
        if not template.exists() or not template.mix_enabled:
            raise UserError(_("The selected product does not have the variant mix enabled."))

        line_values = self._normalize_mix_lines(line_values)
        if not line_values:
            raise UserError(_("Please select at least one variant with a positive quantity."))

        batch = self.env['product.mix.batch'].create({
            'product_tmpl_id': template.id,
            'company_id': self.company_id.id,
        })
        batch._sync_lines_from_values(line_values)
        batch._validate_mix()
        self._create_mix_sale_lines(batch, template)

        if sale_order_line_id:
            placeholder = self.env['sale.order.line'].browse(sale_order_line_id)
            if placeholder.exists() and placeholder.order_id.id == self.id:
                placeholder.unlink()
        # Safety net: remove any leftover template-only placeholder line for
        # this template (a real line always has a product_id or is a section).
        self.order_line.filtered(
            lambda line: line.product_template_id.id == template.id
            and not line.product_id
            and not line.mix_batch_id
        ).unlink()
        return {'mix_batch_id': batch.id}

    def action_update_mix(self, mix_batch_id, line_values):
        """Service layer entry point (edit an existing mix).

        Syncs the batch lines, re-validates and reconciles the grouped
        `sale.order.line` records without creating duplicates.
        """
        self.ensure_one()
        self._check_mix_editable()
        batch = self.env['product.mix.batch'].browse(mix_batch_id)
        if not batch.exists():
            raise UserError(_("The variant mix no longer exists."))
        if batch.company_id.id != self.company_id.id:
            raise UserError(_(
                "You cannot link a variant mix from another company to this sales order."
            ))

        line_values = self._normalize_mix_lines(line_values)
        if not line_values:
            # The whole mix was emptied: remove the group and the batch.
            self.order_line.filtered(lambda line: line.mix_batch_id.id == batch.id).unlink()
            batch.unlink()
            return {'mix_batch_id': False}

        batch._sync_lines_from_values(line_values)
        batch._validate_mix()
        self._sync_mix_sale_lines(batch)
        return {'mix_batch_id': batch.id}

    def action_get_mix_data(self, mix_batch_id):
        self.ensure_one()
        batch = self.env['product.mix.batch'].browse(mix_batch_id)
        return {
            'mix_batch_id': batch.id,
            'product_template_id': batch.product_tmpl_id.id,
            'lines': [
                {'product_id': line.product_id.id, 'quantity': line.quantity}
                for line in batch.line_ids
            ],
        }

    def _normalize_mix_lines(self, line_values):
        """Return a normalized list of ``{'product_id', 'quantity'}``,
        dropping empty / non-positive quantities."""
        result = []
        for value in line_values or []:
            product_id = value.get('product_id')
            quantity = value.get('quantity') or 0
            if product_id and quantity > 0:
                result.append({'product_id': product_id, 'quantity': quantity})
        return result

    def _create_mix_sale_lines(self, batch, template):
        base_seq = max(self.order_line.mapped('sequence') or [0]) + 1
        self.env['sale.order.line'].create({
            'order_id': self.id,
            'display_type': 'line_section',
            'name': _('Mix: %(product)s', product=template.display_name),
            'mix_batch_id': batch.id,
            'sequence': base_seq,
        })
        seq = base_seq + 1
        for line in batch.line_ids:
            self.env['sale.order.line'].create({
                'order_id': self.id,
                'product_id': line.product_id.id,
                'product_uom_qty': line.quantity,
                'mix_batch_id': batch.id,
                'sequence': seq,
            })
            seq += 1

    def _sync_mix_sale_lines(self, batch):
        mix_lines = self.order_line.filtered(lambda line: line.mix_batch_id.id == batch.id)
        section = mix_lines.filtered(lambda line: line.display_type == 'line_section')
        variant_lines = mix_lines - section
        existing_by_product = {line.product_id.id: line for line in variant_lines}
        wanted_ids = set(batch.line_ids.mapped('product_id').ids)
        base = section.sequence or 0

        for idx, bline in enumerate(batch.line_ids):
            pid = bline.product_id.id
            if pid in existing_by_product:
                existing_by_product[pid].write({
                    'product_uom_qty': bline.quantity,
                    'sequence': base + idx + 1,
                })
            else:
                self.env['sale.order.line'].create({
                    'order_id': self.id,
                    'product_id': pid,
                    'product_uom_qty': bline.quantity,
                    'mix_batch_id': batch.id,
                    'sequence': base + idx + 1,
                })
        for line in variant_lines:
            if line.product_id.id not in wanted_ids:
                line.unlink()
