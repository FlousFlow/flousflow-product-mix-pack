from odoo import fields, models, _


class StockMove(models.Model):
    _inherit = 'stock.move'

    mix_batch_id = fields.Many2one(
        comodel_name='product.mix.batch',
        string=_('Mix Batch'),
        ondelete='set null',
        index=True,
        copy=False,
    )


class StockRule(models.Model):
    _inherit = 'stock.rule'

    def _get_custom_move_fields(self):
        fields_list = super()._get_custom_move_fields()
        fields_list += ['mix_batch_id']
        return fields_list
