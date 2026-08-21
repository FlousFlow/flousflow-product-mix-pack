from odoo.tests.common import TransactionCase


class TestProductMixPackReturn(TransactionCase):

    def _create_attribute(self, name, value_names):
        return self.env['product.attribute'].create({
            'name': name,
            'create_variant': 'always',
            'value_ids': [(0, 0, {'name': value}) for value in value_names],
        })

    def _create_template(self, attributes, mix_enabled=True):
        lines = []
        for attribute, values in attributes:
            lines.append((0, 0, {
                'attribute_id': attribute.id,
                'value_ids': [(6, 0, values.ids)],
            }))
        return self.env['product.template'].create({
            'name': 'Mix Product',
            'type': 'consu',
            'is_storable': True,
            'mix_enabled': mix_enabled,
            'attribute_line_ids': lines,
        })

    def _create_sale_order(self):
        partner = self.env['res.partner'].create({'name': 'Test Customer'})
        return self.env['sale.order'].create({'partner_id': partner.id})

    def _complete_delivery(self, picking):
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking._action_done()
        self.assertEqual(picking.state, 'done')

    def _make_return(self, picking, quantities):
        """quantities: dict {product_id: quantity} (missing = 0)."""
        wizard = self.env['stock.return.picking'].with_context(
            active_model='stock.picking',
            active_id=picking.id,
            active_ids=[picking.id],
        ).create({})
        for line in wizard.product_return_moves:
            line.quantity = quantities.get(line.product_id.id, 0)
        return wizard._create_return()

    def _deliver_mix(self, template, variants, quantities):
        order = self._create_sale_order()
        result = order.action_add_mix(
            template.id,
            [{'product_id': v.id, 'quantity': quantities.get(v.id, 1)} for v in variants],
        )
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        order.action_confirm()
        picking = order.picking_ids.filtered(lambda p: p.picking_type_id.code == 'outgoing')
        self._complete_delivery(picking)
        return batch, picking

    def test_01_return_preserves_mix_batch(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids
        quantities = {variants[0].id: 4, variants[1].id: 4}
        batch, picking = self._deliver_mix(template, variants, quantities)

        return_picking = self._make_return(picking, quantities)
        return_moves = return_picking.move_ids
        self.assertEqual(len(return_moves), 2)
        self.assertEqual(set(return_moves.mapped('mix_batch_id').ids), {batch.id})

    def test_02_partial_return_traceability(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids
        quantities = {variants[0].id: 4, variants[1].id: 4}
        batch, picking = self._deliver_mix(template, variants, quantities)

        # Return only the first variant.
        return_picking = self._make_return(picking, {variants[0].id: 4})
        return_moves = return_picking.move_ids
        self.assertEqual(len(return_moves), 1)
        self.assertEqual(return_moves.product_id.id, variants[0].id)
        self.assertEqual(return_moves.mix_batch_id.id, batch.id)

        summary = batch._get_mix_return_summary()
        returned_products = {item['product_id'] for item in summary}
        self.assertEqual(returned_products, {variants[0].id})
        summary_by_id = {item['product_id']: item for item in summary}
        self.assertEqual(summary_by_id[variants[0].id]['returned_quantity'], 4)

    def test_03_normal_product_return_standard(self):
        product = self.env['product.template'].create({
            'name': 'Plain Product',
            'type': 'consu',
            'is_storable': True,
        })
        variant = product.product_variant_ids[:1]
        order = self._create_sale_order()
        order.order_line = [(0, 0, {
            'product_id': variant.id,
            'product_uom_qty': 3,
        })]
        order.action_confirm()
        picking = order.picking_ids.filtered(lambda p: p.picking_type_id.code == 'outgoing')
        self._complete_delivery(picking)

        return_picking = self._make_return(picking, {variant.id: 3})
        self.assertTrue(return_picking)
        self.assertFalse(return_picking.move_ids.mapped('mix_batch_id'))

    def test_04_returns_smart_button(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids
        quantities = {variants[0].id: 4, variants[1].id: 4}
        batch, picking = self._deliver_mix(template, variants, quantities)

        return_picking = self._make_return(picking, quantities)
        self.assertIn(return_picking.id, batch.return_picking_ids.ids)
        self.assertEqual(batch.return_picking_count, 1)

    def test_05_return_wizard_unchanged(self):
        # The wizard model must expose no extra mix fields.
        line_fields = self.env['stock.return.picking.line']._fields
        self.assertFalse(any(name.startswith('mix_') for name in line_fields))

        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids
        quantities = {variants[0].id: 2, variants[1].id: 2}
        _, picking = self._deliver_mix(template, variants, quantities)

        wizard = self.env['stock.return.picking'].with_context(
            active_model='stock.picking',
            active_id=picking.id,
            active_ids=[picking.id],
        ).create({})
        self.assertTrue(wizard.product_return_moves)
        # The wizard still lists one line per delivered move (standard behaviour).
        self.assertEqual(len(wizard.product_return_moves), 2)
