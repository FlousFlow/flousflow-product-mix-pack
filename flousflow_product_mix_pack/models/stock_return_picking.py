from odoo import models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _prepare_return_move_default_values(self, move_id):
        """Preserve mix traceability when Odoo creates a return picking.

        Odoo 20 creates returns directly through ``stock.picking._create_return``;
        the former ``stock.return.picking.line`` wizard model no longer exists.
        """
        vals = super()._prepare_return_move_default_values(move_id)
        if move_id.mix_batch_id:
            vals['mix_batch_id'] = move_id.mix_batch_id.id
        return vals
