from odoo import _, fields, models
from odoo.exceptions import UserError


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    mix_batch_id = fields.Many2one(
        comodel_name='product.mix.batch',
        string=_('Mix Batch'),
        ondelete='set null',
        index=True,
        copy=False,
    )

    def get_mix_description(self):
        """Return the human-readable variant summary for a mix section line
        (e.g. ``2× Black 38, 1× White 40``) so the invoice report can show one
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

    def _get_mix_variant_invoice_lines(self):
        """Return the hidden product lines represented by this mix section."""
        self.ensure_one()
        if self.display_type != 'line_section' or not self.mix_batch_id:
            return self.env['account.move.line']
        return self.move_id.invoice_line_ids.filtered(
            lambda line: line.mix_batch_id == self.mix_batch_id
            and line.display_type == 'product'
            and line.product_id
        )

    def get_mix_total_quantity(self):
        """Total quantity displayed for the aggregated mix row."""
        return sum(self._get_mix_variant_invoice_lines().mapped('quantity'))

    def get_mix_unit_price(self):
        """Weighted average sale price per piece for the aggregated mix row."""
        lines = self._get_mix_variant_invoice_lines()
        quantity = sum(lines.mapped('quantity'))
        if not quantity:
            return 0.0
        return sum(line.price_unit * line.quantity for line in lines) / quantity


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _check_mix_editable(self):
        for move in self:
            if move.state != 'draft':
                raise UserError(_("You cannot add or edit a variant mix on a posted journal entry."))

    def action_open_mix_configurator(self):
        """Return the client action that opens the mix configurator for this
        customer invoice (Add Mix, or Edit Mix when there is a single mix)."""
        self.ensure_one()
        edit = self.env.context.get('mix_edit')
        context = {'move_id': self.id}
        mix_batches = self.invoice_line_ids.mapped('mix_batch_id').filtered(lambda b: b)
        if edit and len(mix_batches) == 1:
            context['mix_batch_id'] = mix_batches.id
        return {
            'type': 'ir.actions.client',
            'tag': 'flousflow_product_mix_pack.account_move_mix',
            'context': context,
        }

    def action_add_mix(self, product_tmpl_id, line_values):
        """Service layer entry point (new mix on a direct customer invoice).

        Creates the `product.mix.batch`, syncs and validates its lines, then
        creates one `account.move.line` per variant — all atomically. It never
        creates any `stock.move`.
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
        self._create_mix_invoice_lines(batch)
        return {'mix_batch_id': batch.id}

    def action_update_mix(self, mix_batch_id, line_values):
        """Service layer entry point (edit an existing mix on a draft invoice)."""
        self.ensure_one()
        self._check_mix_editable()
        batch = self.env['product.mix.batch'].browse(mix_batch_id)
        if not batch.exists():
            raise UserError(_("The variant mix no longer exists."))
        if batch.company_id.id != self.company_id.id:
            raise UserError(_(
                "You cannot link a variant mix from another company to this invoice."
            ))

        line_values = self._normalize_mix_lines(line_values)
        if not line_values:
            self.invoice_line_ids.filtered(
                lambda line: line.mix_batch_id.id == batch.id
            ).unlink()
            batch.unlink()
            return {'mix_batch_id': False}

        batch._sync_lines_from_values(line_values)
        batch._validate_mix()
        self._sync_mix_invoice_lines(batch)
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
        result = []
        for value in line_values or []:
            product_id = value.get('product_id')
            quantity = value.get('quantity') or 0
            if product_id and quantity > 0:
                result.append({'product_id': product_id, 'quantity': quantity})
        return result

    def _create_mix_invoice_lines(self, batch):
        base_seq = max(self.invoice_line_ids.mapped('sequence') or [0]) + 1
        self.env['account.move.line'].create({
            'move_id': self.id,
            'display_type': 'line_section',
            'name': _('Mix: %(product)s', product=batch.product_tmpl_id.display_name),
            'mix_batch_id': batch.id,
            'sequence': base_seq,
        })
        seq = base_seq + 1
        for line in batch.line_ids:
            self.env['account.move.line'].create({
                'move_id': self.id,
                'product_id': line.product_id.id,
                'product_uom_id': line.product_id.uom_id.id,
                'quantity': line.quantity,
                'mix_batch_id': batch.id,
                'sequence': seq,
            })
            seq += 1

    def _sync_mix_invoice_lines(self, batch):
        mix_lines = self.invoice_line_ids.filtered(lambda line: line.mix_batch_id.id == batch.id)
        section = mix_lines.filtered(lambda line: line.display_type == 'line_section')
        variant_lines = mix_lines - section
        existing_by_product = {line.product_id.id: line for line in variant_lines}
        wanted_ids = set(batch.line_ids.mapped('product_id').ids)

        for bline in batch.line_ids:
            pid = bline.product_id.id
            if pid in existing_by_product:
                existing_by_product[pid].quantity = bline.quantity
            else:
                self.env['account.move.line'].create({
                    'move_id': self.id,
                    'product_id': pid,
                    'product_uom_id': bline.product_id.uom_id.id,
                    'quantity': bline.quantity,
                    'mix_batch_id': batch.id,
                })
        for line in variant_lines:
            if line.product_id.id not in wanted_ids:
                line.unlink()
