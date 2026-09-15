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
        parts = self.get_mix_description_lines()
        return ' — ' + ', '.join(parts) if parts else ''

    def get_mix_description_lines(self):
        """Return one readable description line for each selected variant."""
        self.ensure_one()
        if self.display_type != 'line_section' or not self.mix_batch_id:
            return []
        result = []
        for line in self.mix_batch_id.line_ids:
            quantity = int(line.quantity) if line.quantity == int(line.quantity) else line.quantity
            result.append('%s× %s' % (quantity, line.product_id.display_name))
        return result

    def _get_mix_variant_sale_lines(self):
        """Return the hidden product lines represented by this mix section."""
        self.ensure_one()
        if self.display_type != 'line_section' or not self.mix_batch_id:
            return self.env['sale.order.line']
        return self.order_id.order_line.filtered(
            lambda line: line.mix_batch_id == self.mix_batch_id
            and not line.display_type
            and line.product_id
        )

    def get_mix_total_quantity(self):
        """Total quantity displayed for the aggregated mix row."""
        return sum(self._get_mix_variant_sale_lines().mapped('product_uom_qty'))

    def get_mix_unit_price(self):
        """Weighted average sale price per piece for the aggregated mix row.

        Variant lines remain the source of truth.  A weighted average keeps
        the displayed quantity × unit price consistent with the section total
        even when variants have different prices.
        """
        lines = self._get_mix_variant_sale_lines()
        quantity = sum(lines.mapped('product_uom_qty'))
        if not quantity:
            return 0.0
        return sum(line.price_unit * line.product_uom_qty for line in lines) / quantity
