from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase


class TestProductMixPackStock(TransactionCase):

    def _create_attribute(self, name, value_names):
        return self.env['product.attribute'].create({
            'name': name,
            'create_variant': 'always',
            'value_ids': [(0, 0, {'name': value}) for value in value_names],
        })

    def _create_template(self, attributes, mix_enabled=True, type='consu', is_storable=True):
        lines = []
        for attribute, values in attributes:
            lines.append((0, 0, {
                'attribute_id': attribute.id,
                'value_ids': [(6, 0, values.ids)],
            }))
        return self.env['product.template'].create({
            'name': 'Mix Product',
            'type': type,
            'is_storable': is_storable,
            'mix_enabled': mix_enabled,
            'attribute_line_ids': lines,
        })

    def _create_sale_order(self):
        partner = self.env['res.partner'].create({'name': 'Test Customer'})
        return self.env['sale.order'].create({'partner_id': partner.id})

    def _create_internal_picking(self):
        picking_type = self.env.ref('stock.picking_type_internal')
        return self.env['stock.picking'].create({'picking_type_id': picking_type.id})

    def _mark_picking_done(self, picking):
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking._action_done()

    def test_01_sale_delivery_inherits_mix(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids

        order = self._create_sale_order()
        result = order.action_add_mix(
            template.id,
            [{'product_id': variant.id, 'quantity': 5} for variant in variants],
        )
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        order.action_confirm()

        picking = order.picking_ids.filtered(lambda p: p.picking_type_id.code == 'outgoing')
        self.assertTrue(picking, "A delivery picking should have been created.")
        moves = picking.move_ids.filtered(lambda m: m.mix_batch_id.id == batch.id)
        self.assertEqual(len(moves), 2)
        self.assertEqual(set(moves.mapped('product_id').ids), set(variants.ids))
        self.assertEqual(sum(moves.mapped('product_uom_qty')), 10)

    def test_02_mix_batch_flows_to_delivery_moves(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids

        order = self._create_sale_order()
        result = order.action_add_mix(
            template.id,
            [{'product_id': variant.id, 'quantity': 5} for variant in variants],
        )
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        order.action_confirm()

        picking = order.picking_ids.filtered(lambda p: p.picking_type_id.code == 'outgoing')
        moves = picking.move_ids
        self.assertTrue(moves)
        self.assertEqual(len(set(moves.mapped('mix_batch_id').ids)), 1)
        self.assertEqual(moves.mapped('mix_batch_id').id, batch.id)

    def test_03_internal_transfer_add_mix(self):
        attributes = [
            self._create_attribute('Attr %s' % i, ['V%sa' % i, 'V%sb' % i])
            for i in range(1, 6)
        ]
        template = self._create_template([(attr, attr.value_ids) for attr in attributes])
        variants = template.product_variant_ids[:3]

        picking = self._create_internal_picking()
        result = picking.action_add_mix(
            template.id,
            [{'product_id': variant.id, 'quantity': 3} for variant in variants],
        )
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        moves = picking.move_ids.filtered(lambda m: m.mix_batch_id.id == batch.id)
        self.assertEqual(len(moves), 3)
        self.assertEqual(set(moves.mapped('product_id').ids), set(variants.ids))
        self.assertEqual(sum(moves.mapped('product_uom_qty')), 9)

    def test_04_availability_from_location(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variant = template.product_variant_ids[:1]

        picking = self._create_internal_picking()
        self.env['stock.quant']._update_available_quantity(
            variant, picking.location_id, 5,
        )

        data = template.get_mix_variants_data(location_id=picking.location_id.id)
        variant_data = next(item for item in data if item['id'] == variant.id)
        self.assertEqual(variant_data['free_qty'], 5)

        # Requested quantity above available: allowed (no blocking).
        result = picking.action_add_mix(
            template.id,
            [{'product_id': variant.id, 'quantity': 10}],
        )
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        move = picking.move_ids.filtered(lambda m: m.mix_batch_id.id == batch.id)
        self.assertEqual(len(move), 1)
        self.assertEqual(move.product_uom_qty, 10)

    def test_05_edit_mix_on_picking(self):
        attribute = self._create_attribute('Size', ['S', 'M', 'L'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids

        picking = self._create_internal_picking()
        result = picking.action_add_mix(template.id, [
            {'product_id': variants[0].id, 'quantity': 10},
            {'product_id': variants[1].id, 'quantity': 20},
        ])
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])

        picking.action_update_mix(batch.id, [
            {'product_id': variants[0].id, 'quantity': 5},
            {'product_id': variants[1].id, 'quantity': 0},
            {'product_id': variants[2].id, 'quantity': 15},
        ])

        moves = picking.move_ids.filtered(lambda m: m.mix_batch_id.id == batch.id)
        self.assertEqual(len(moves), 2)
        by_product = {m.product_id.id: m.product_uom_qty for m in moves}
        self.assertEqual(by_product[variants[0].id], 5)
        self.assertEqual(by_product[variants[2].id], 15)
        self.assertNotIn(variants[1].id, by_product)

    def test_06_done_picking_blocks_edit(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variant = template.product_variant_ids[:1]

        picking = self._create_internal_picking()
        result = picking.action_add_mix(template.id, [{'product_id': variant.id, 'quantity': 10}])
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])

        self._mark_picking_done(picking)
        self.assertEqual(picking.state, 'done')
        with self.assertRaises(UserError):
            picking.action_update_mix(batch.id, [{'product_id': variant.id, 'quantity': 5}])

    def test_07_multi_company_reject(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variant = template.product_variant_ids[:1]

        picking = self._create_internal_picking()
        company_b = self._make_company('Company B')
        batch_b = self.env['product.mix.batch'].create({
            'product_tmpl_id': template.id,
            'company_id': company_b.id,
        })
        with self.assertRaises(UserError):
            picking.action_update_mix(batch_b.id, [{'product_id': variant.id, 'quantity': 5}])

    def test_08_non_mix_product_standard_picking(self):
        product = self.env['product.template'].create({
            'name': 'Plain Product',
            'type': 'consu',
            'is_storable': True,
        })
        variant = product.product_variant_ids[:1]

        picking = self._create_internal_picking()
        move = self.env['stock.move'].create({
            'picking_id': picking.id,
            'product_id': variant.id,
            'product_uom_qty': 1,
            'product_uom': product.uom_id.id,
            'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id,
            'company_id': self.env.company.id,
        })
        self.assertFalse(move.mix_batch_id)
        self.assertEqual(move.product_id.id, variant.id)

        # The mix flow refuses a non-mix template.
        with self.assertRaises(UserError):
            picking.action_add_mix(product.id, [{'product_id': variant.id, 'quantity': 1}])

    def _make_company(self, name):
        values = {'name': name}
        company_model = self.env['res.company']
        if 'inventory_period' in company_model._fields:
            values['inventory_period'] = 'monthly'
        if 'security_lead' in company_model._fields:
            values['security_lead'] = 0.0
        self._relax_orphan_not_null_columns()
        return company_model.create(values)

    def _relax_orphan_not_null_columns(self):
        known = set(self.env['res.company']._fields)
        self.env.cr.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'res_company' AND is_nullable = 'NO'
        """)
        for (column,) in self.env.cr.fetchall():
            if column not in known:
                self.env.cr.execute(
                    'ALTER TABLE res_company ALTER COLUMN "%s" DROP NOT NULL' % column
                )
