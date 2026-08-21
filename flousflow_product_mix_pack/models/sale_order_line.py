from odoo import fields, models, _


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    mix_batch_id = fields.Many2one(
        comodel_name='product.mix.batch',
        string=_('Mix Batch'),
        ondelete='set null',
        index=True,
        copy=False,
    )
    is_mix_product = fields.Boolean(
        string=_('Is Mix Product'),
        related='product_template_id.mix_enabled',
    )

    def _prepare_procurement_values(self):
        """Propagate the mix batch to the stock moves created from this line.

        (Method defined in `sale_stock`; `sale_stock` is a dependency.)
        """
        values = super()._prepare_procurement_values()
        if self.mix_batch_id:
            values['mix_batch_id'] = self.mix_batch_id.id
        return values

    def _prepare_invoice_line(self, **optional_values):
        """Propagate the mix batch to the invoice lines created from this line."""
        values = super()._prepare_invoice_line(**optional_values)
        if self.mix_batch_id:
            values['mix_batch_id'] = self.mix_batch_id.id
        return values

    def get_mix_description(self):
        """Return the variant summary for a mix section line (e.g.
        ``2× Black 38, 1× White 40``) so the quotation/invoice report shows one
        aggregated line per mix. Empty string for non-mix lines.
        """
        self.ensure_one()
        if self.display_type != 'line_section' or not self.mix_batch_id:
            return ''
        parts = []
        for line in self.mix_batch_id.line_ids:
            quantity = int(line.quantity) if line.quantity == int(line.quantity) else line.quantity
            parts.append('%s× %s' % (quantity, line.product_id.display_name))
        return ' — ' + ', '.join(parts) if parts else ''
