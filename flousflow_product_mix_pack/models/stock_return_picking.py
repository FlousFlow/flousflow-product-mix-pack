from odoo import models


class StockReturnPickingLine(models.TransientModel):
    _inherit = 'stock.return.picking.line'

    def _prepare_move_default_values(self, new_picking):
        """Preserve the mix batch on the reverse move when returning a mix
        delivery (traceability only — the return wizard behaviour is unchanged).
        """
        vals = super()._prepare_move_default_values(new_picking)
        if self.move_id and self.move_id.mix_batch_id:
            vals['mix_batch_id'] = self.move_id.mix_batch_id.id
        return vals
