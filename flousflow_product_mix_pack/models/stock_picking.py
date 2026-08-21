from odoo import _, api, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _check_mix_editable(self):
        for picking in self:
            if picking.state == 'done':
                raise UserError(_("You cannot add or edit a variant mix on a done transfer."))
            if picking.state == 'cancel':
                raise UserError(_("You cannot add or edit a variant mix on a cancelled transfer."))

    def action_open_mix_configurator(self):
        """Return the client action that opens the mix configurator for this
        transfer (Add Mix, or Edit Mix when the context asks for it and there
        is a single existing mix)."""
        self.ensure_one()
        edit = self.env.context.get('mix_edit')
        context = {
            'picking_id': self.id,
            'location_id': self.location_id.id,
        }
        mix_batches = self.move_ids.mapped('mix_batch_id').filtered(lambda b: b)
        if edit and len(mix_batches) == 1:
            context['mix_batch_id'] = mix_batches.id
        return {
            'type': 'ir.actions.client',
            'tag': 'flousflow_product_mix_pack.picking_mix',
            'context': context,
        }

    def action_add_mix(self, product_tmpl_id, line_values):
        """Service layer entry point (new mix on a transfer).

        Creates the `product.mix.batch`, syncs and validates its lines, then
        creates one `stock.move` per variant — all atomically.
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
        self._create_mix_stock_moves(batch)
        return {'mix_batch_id': batch.id}

    def action_update_mix(self, mix_batch_id, line_values):
        """Service layer entry point (edit an existing mix on a transfer)."""
        self.ensure_one()
        self._check_mix_editable()
        batch = self.env['product.mix.batch'].browse(mix_batch_id)
        if not batch.exists():
            raise UserError(_("The variant mix no longer exists."))
        if batch.company_id.id != self.company_id.id:
            raise UserError(_(
                "You cannot link a variant mix from another company to this transfer."
            ))

        line_values = self._normalize_mix_lines(line_values)
        if not line_values:
            self.move_ids.filtered(
                lambda move: move.mix_batch_id.id == batch.id and move.state == 'draft'
            ).unlink()
            batch.unlink()
            return {'mix_batch_id': False}

        batch._sync_lines_from_values(line_values)
        batch._validate_mix()
        self._sync_mix_stock_moves(batch)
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

    def _create_mix_stock_moves(self, batch):
        for line in batch.line_ids:
            self.env['stock.move'].create({
                'picking_id': self.id,
                'product_id': line.product_id.id,
                'product_uom_qty': line.quantity,
                'product_uom': line.product_id.uom_id.id,
                'location_id': self.location_id.id,
                'location_dest_id': self.location_dest_id.id,
                'company_id': self.company_id.id,
                'mix_batch_id': batch.id,
            })

    def _sync_mix_stock_moves(self, batch):
        mix_moves = self.move_ids.filtered(lambda move: move.mix_batch_id.id == batch.id)
        existing_by_product = {
            move.product_id.id: move
            for move in mix_moves
            if move.state == 'draft'
        }
        wanted_ids = set(batch.line_ids.mapped('product_id').ids)

        for bline in batch.line_ids:
            pid = bline.product_id.id
            if pid in existing_by_product:
                existing_by_product[pid].product_uom_qty = bline.quantity
            else:
                self.env['stock.move'].create({
                    'picking_id': self.id,
                    'product_id': pid,
                    'product_uom_qty': bline.quantity,
                    'product_uom': bline.product_id.uom_id.id,
                    'location_id': self.location_id.id,
                    'location_dest_id': self.location_dest_id.id,
                    'company_id': self.company_id.id,
                    'mix_batch_id': batch.id,
                })
        for move in mix_moves:
            if move.state == 'draft' and move.product_id.id not in wanted_ids:
                move.unlink()
