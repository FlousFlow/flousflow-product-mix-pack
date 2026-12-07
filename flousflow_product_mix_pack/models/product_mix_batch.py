import math

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.float_utils import float_compare, float_is_zero

from .product_template import MIX_QUANTITY_RULE_SELECTION


class ProductMixBatch(models.Model):
    _name = 'product.mix.batch'
    _description = 'Product Mix Batch'
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char(
        string=_('Reference'),
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
    )
    product_tmpl_id = fields.Many2one(
        comodel_name='product.template',
        string=_('Product'),
        required=True,
        ondelete='restrict',
        check_company=True,
        domain="[('mix_enabled', '=', True)]",
        help=_('The product whose variants are grouped in this mix.'),
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string=_('Company'),
        required=True,
        default=lambda self: self.env.company,
    )
    quantity_rule = fields.Selection(
        selection=MIX_QUANTITY_RULE_SELECTION,
        string=_('Quantity Rule'),
        required=True,
        default='free',
        help=_(
            "Rule applied to the total quantity of a mix before it can be "
            "confirmed."
        ),
    )
    exact_qty = fields.Float(
        string=_('Exact Qty'),
        default=24.0,
        digits='Product Unit',
        help=_("Required only when the quantity rule is 'Exact Quantity'."),
    )
    min_qty = fields.Float(
        string=_('Minimum Qty'),
        digits='Product Unit',
        help=_("Required when the quantity rule is 'Minimum Quantity' or 'Min & Max'."),
    )
    max_qty = fields.Float(
        string=_('Maximum Qty'),
        digits='Product Unit',
        help=_("Required when the quantity rule is 'Maximum Quantity' or 'Min & Max'."),
    )
    multiple_qty = fields.Float(
        string=_('Multiple Qty'),
        default=1.0,
        digits='Product Unit',
        help=_("Required when the quantity rule is 'Multiple Of'."),
    )
    total_qty = fields.Float(
        string=_('Total Quantity'),
        compute='_compute_total_qty',
        store=True,
        digits='Product Unit',
        help=_('Total quantity of all lines in this mix.'),
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('confirmed', 'Confirmed'),
            ('done', 'Done'),
        ],
        string=_('Status'),
        default='draft',
        required=True,
    )
    note = fields.Text(string=_('Note'))
    line_ids = fields.One2many(
        comodel_name='product.mix.batch.line',
        inverse_name='mix_batch_id',
        string=_('Lines'),
        help=_('The variants selected in this mix and their quantities.'),
    )
    sale_order_ids = fields.Many2many(
        comodel_name='sale.order',
        string=_('Sales Orders'),
        compute='_compute_sale_order_ids',
    )
    sale_order_count = fields.Integer(
        string=_('Sales Order Count'),
        compute='_compute_sale_order_ids',
    )
    picking_ids = fields.Many2many(
        comodel_name='stock.picking',
        string=_('Transfers'),
        compute='_compute_picking_ids',
    )
    picking_count = fields.Integer(
        string=_('Transfer Count'),
        compute='_compute_picking_ids',
    )
    invoice_ids = fields.Many2many(
        comodel_name='account.move',
        string=_('Invoices'),
        compute='_compute_invoice_ids',
    )
    invoice_count = fields.Integer(
        string=_('Invoice Count'),
        compute='_compute_invoice_ids',
    )
    return_picking_ids = fields.Many2many(
        comodel_name='stock.picking',
        string=_('Returns'),
        compute='_compute_return_picking_ids',
    )
    return_picking_count = fields.Integer(
        string=_('Return Count'),
        compute='_compute_return_picking_ids',
    )
    return_summary_text = fields.Text(
        string=_('Returns Summary'),
        compute='_compute_return_summary_text',
    )

    @api.depends('line_ids')
    def _compute_sale_order_ids(self):
        if not self:
            return
        lines = self.env['sale.order.line'].search([
            ('mix_batch_id', 'in', self.ids),
        ])
        for batch in self:
            orders = lines.filtered(lambda line: line.mix_batch_id.id == batch.id).mapped('order_id')
            batch.sale_order_ids = orders
            batch.sale_order_count = len(orders)

    @api.depends('line_ids')
    def _compute_picking_ids(self):
        if not self:
            return
        moves = self.env['stock.move'].search([
            ('mix_batch_id', 'in', self.ids),
        ])
        for batch in self:
            pickings = moves.filtered(lambda move: move.mix_batch_id.id == batch.id).mapped('picking_id')
            batch.picking_ids = pickings
            batch.picking_count = len(pickings)

    @api.depends('line_ids')
    def _compute_invoice_ids(self):
        if not self:
            return
        lines = self.env['account.move.line'].search([
            ('mix_batch_id', 'in', self.ids),
        ])
        for batch in self:
            invoices = lines.filtered(lambda line: line.mix_batch_id.id == batch.id).mapped('move_id')
            batch.invoice_ids = invoices
            batch.invoice_count = len(invoices)

    @api.depends('line_ids')
    def _compute_return_picking_ids(self):
        if not self:
            return
        return_moves = self.env['stock.move'].search([
            ('mix_batch_id', 'in', self.ids),
            ('origin_returned_move_id', '!=', False),
        ])
        for batch in self:
            pickings = return_moves.filtered(
                lambda move: move.mix_batch_id.id == batch.id
            ).mapped('picking_id')
            batch.return_picking_ids = pickings
            batch.return_picking_count = len(pickings)

    @api.depends('line_ids')
    def _compute_return_summary_text(self):
        for batch in self:
            batch.return_summary_text = '\n'.join(
                '%s = %s' % (item['display_name'], item['returned_quantity'])
                for item in batch._get_mix_return_summary()
            )

    def _get_mix_return_summary(self):
        """Return the original vs returned quantities for this mix.

        :return: list of ``{'product_id', 'display_name', 'original_quantity',
            'returned_quantity'}`` (only variants that were returned at least
            once).
        """
        self.ensure_one()
        return_moves = self.env['stock.move'].search([
            ('mix_batch_id', '=', self.id),
            ('origin_returned_move_id', '!=', False),
            ('state', '!=', 'cancel'),
        ])
        summary = []
        for line in self.line_ids:
            returned = sum(
                move.product_uom_qty
                for move in return_moves.filtered(lambda m: m.product_id.id == line.product_id.id)
            )
            if returned:
                summary.append({
                    'product_id': line.product_id.id,
                    'display_name': line.product_id.display_name,
                    'original_quantity': line.quantity,
                    'returned_quantity': returned,
                })
        return summary

    @api.depends('line_ids.quantity')
    def _compute_total_qty(self):
        for batch in self:
            batch.total_qty = sum(batch.line_ids.mapped('quantity'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            tmpl_id = vals.get('product_tmpl_id')
            if isinstance(tmpl_id, int) and tmpl_id:
                template = self.env['product.template'].browse(tmpl_id)
                if template.exists() and 'quantity_rule' not in vals:
                    vals['quantity_rule'] = template.mix_quantity_rule
                    vals['exact_qty'] = template.mix_exact_qty
                    vals['min_qty'] = template.mix_min_qty
                    vals['max_qty'] = template.mix_max_qty
                    vals['multiple_qty'] = template.mix_multiple_qty
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('product.mix.batch') or _('New')
        return super().create(vals_list)

    def _validate_mix(self):
        """Centralized server-side validation of a mix batch.

        Checks line integrity (positive quantity, variant belonging to the
        template, valid and non-archived variant) then applies the quantity
        rule on the total quantity.
        """
        self.ensure_one()
        lines = self.line_ids
        if not lines:
            raise ValidationError(_("Please add at least one variant line to the mix."))
        for line in lines:
            line._validate_mix_line()

        total = sum(lines.mapped('quantity'))
        precision = self.env['decimal.precision'].precision_get('Product Unit')
        rule = self.quantity_rule

        if rule == 'exact':
            if float_compare(total, self.exact_qty, precision_digits=precision) != 0:
                raise ValidationError(_(
                    "The selected mix must contain exactly %(qty)s units.",
                    qty=self._format_qty(self.exact_qty),
                ))
        elif rule == 'min':
            if float_compare(total, self.min_qty, precision_digits=precision) < 0:
                raise ValidationError(_(
                    "The selected mix must contain at least %(qty)s units.",
                    qty=self._format_qty(self.min_qty),
                ))
        elif rule == 'max':
            if float_compare(total, self.max_qty, precision_digits=precision) > 0:
                raise ValidationError(_(
                    "The selected mix must contain at most %(qty)s units.",
                    qty=self._format_qty(self.max_qty),
                ))
        elif rule == 'min_max':
            if float_compare(total, self.min_qty, precision_digits=precision) < 0:
                raise ValidationError(_(
                    "The selected mix must contain at least %(qty)s units.",
                    qty=self._format_qty(self.min_qty),
                ))
            if float_compare(total, self.max_qty, precision_digits=precision) > 0:
                raise ValidationError(_(
                    "The selected mix must contain at most %(qty)s units.",
                    qty=self._format_qty(self.max_qty),
                ))
        elif rule == 'multiple':
            if float_compare(self.multiple_qty, 0.0, precision_digits=precision) <= 0:
                raise ValidationError(_("The multiple quantity must be greater than zero."))
            if not float_is_zero(math.fmod(total, self.multiple_qty), precision_digits=precision):
                raise ValidationError(_(
                    "The selected mix quantity must be a multiple of %(qty)s units.",
                    qty=self._format_qty(self.multiple_qty),
                ))

    def action_confirm(self):
        for batch in self:
            batch._validate_mix()
        self.write({'state': 'confirmed'})

    def _sync_lines_from_values(self, line_values):
        """Reconcile the batch lines with ``line_values`` (list of
        ``{'product_id', 'quantity'}``) without duplicating any variant."""
        self.ensure_one()
        wanted = {
            value['product_id']: value['quantity']
            for value in line_values
            if value.get('quantity', 0) > 0
        }
        existing = {line.product_id.id: line for line in self.line_ids}
        for product_id, quantity in wanted.items():
            if product_id in existing:
                existing[product_id].quantity = quantity
            else:
                self.env['product.mix.batch.line'].create({
                    'mix_batch_id': self.id,
                    'product_id': product_id,
                    'quantity': quantity,
                })
        for line in self.line_ids:
            if line.product_id.id not in wanted:
                line.unlink()

    def action_view_sale_orders(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Sales Orders'),
            'res_model': 'sale.order',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.sale_order_ids.ids)],
        }

    def action_view_pickings(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Transfers'),
            'res_model': 'stock.picking',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.picking_ids.ids)],
        }

    def action_view_invoices(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Invoices'),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.invoice_ids.ids)],
        }

    def action_view_returns(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Returns'),
            'res_model': 'stock.picking',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.return_picking_ids.ids)],
        }

    def unlink(self):
        for batch in self:
            if batch.state != 'draft':
                raise UserError(_("You can only delete a mix in draft state."))
        return super().unlink()

    @staticmethod
    def _format_qty(qty):
        if qty == int(qty):
            return str(int(qty))
        return str(qty)


class ProductMixBatchLine(models.Model):
    _name = 'product.mix.batch.line'
    _description = 'Product Mix Batch Line'
    _check_company_auto = True

    mix_batch_id = fields.Many2one(
        comodel_name='product.mix.batch',
        string=_('Mix Batch'),
        required=True,
        ondelete='cascade',
        index=True,
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string=_('Company'),
        related='mix_batch_id.company_id',
        store=True,
        precompute=True,
    )
    product_id = fields.Many2one(
        comodel_name='product.product',
        string=_('Variant'),
        required=True,
        check_company=True,
        domain="[('product_tmpl_id', '=', parent.product_tmpl_id)]",
    )
    product_uom_id = fields.Many2one(
        comodel_name='uom.uom',
        string=_('Unit of Measure'),
        related='product_id.uom_id',
        readonly=True,
    )
    quantity = fields.Float(
        string=_('Quantity'),
        required=True,
        default=1.0,
        digits='Product Unit',
    )
    available_qty = fields.Float(
        string=_('Available Quantity'),
        related='product_id.free_qty',
        readonly=True,
        digits='Product Unit',
    )

    _product_uniq = models.Constraint(
        'unique(mix_batch_id, product_id)',
        _('The same variant cannot be added twice to the same mix.'),
    )

    def _validate_mix_line(self):
        self.ensure_one()
        product = self.product_id
        if not product:
            return
        batch = self.mix_batch_id
        if self.quantity <= 0:
            raise ValidationError(_(
                "The quantity for variant %(variant)s must be greater than zero.",
                variant=product.display_name,
            ))
        if product.product_tmpl_id.id != batch.product_tmpl_id.id:
            raise ValidationError(_(
                "The variant %(variant)s does not belong to the product %(product)s.",
                variant=product.display_name,
                product=batch.product_tmpl_id.display_name,
            ))
        if not product.active:
            raise ValidationError(_(
                "The variant %(variant)s is archived and cannot be used in a mix.",
                variant=product.display_name,
            ))
        if batch.product_tmpl_id.attribute_line_ids and not product._is_variant_possible():
            raise ValidationError(_(
                "The variant %(variant)s is not a valid combination of the product %(product)s.",
                variant=product.display_name,
                product=batch.product_tmpl_id.display_name,
            ))
