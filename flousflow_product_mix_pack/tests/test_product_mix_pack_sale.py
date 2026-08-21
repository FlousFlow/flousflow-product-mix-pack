from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase


class TestProductMixPackSale(TransactionCase):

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
            'mix_enabled': mix_enabled,
            'attribute_line_ids': lines,
        })

    def _create_sale_order(self, pricelist=False, company_id=False):
        partner = self.env['res.partner'].create({'name': 'Test Customer'})
        vals = {'partner_id': partner.id}
        if pricelist:
            vals['pricelist_id'] = pricelist.id
        if company_id:
            vals['company_id'] = company_id
        return self.env['sale.order'].create(vals)

    def _make_company(self, name):
        """Create a company robustly in this environment (see Phase 1 tests)."""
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

    def test_01_non_mix_product_standard_behavior(self):
        product = self.env['product.template'].create({
            'name': 'Plain Product',
            'type': 'consu',
        })
        res = product.get_single_product_variant()
        self.assertNotEqual(res.get('mode'), 'mix')
        self.assertTrue(res.get('product_id'))

    def test_02_mix_creates_variant_lines(self):
        attributes = [
            self._create_attribute('Attr %s' % i, ['V%sa' % i, 'V%sb' % i])
            for i in range(1, 6)
        ]
        template = self._create_template([(attr, attr.value_ids) for attr in attributes])
        self.assertEqual(len(template.product_variant_ids), 32)

        variants = template.product_variant_ids[:3]
        order = self._create_sale_order()
        result = order.action_add_mix(
            template.id,
            [{'product_id': variant.id, 'quantity': 8} for variant in variants],
        )
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        mix_lines = order.order_line.filtered(lambda line: line.mix_batch_id.id == batch.id)
        variant_lines = mix_lines.filtered(lambda line: line.display_type != 'line_section')
        section = mix_lines.filtered(lambda line: line.display_type == 'line_section')

        self.assertEqual(len(variant_lines), 3)
        self.assertEqual(
            set(variant_lines.mapped('product_id').ids),
            set(variants.ids),
        )
        self.assertEqual(sum(variant_lines.mapped('product_uom_qty')), 24)
        self.assertEqual(len(section), 1)

    def test_03_lines_share_one_mix_batch(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids

        order = self._create_sale_order()
        result = order.action_add_mix(
            template.id,
            [{'product_id': variant.id, 'quantity': 5} for variant in variants],
        )
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        mix_lines = order.order_line.filtered(lambda line: line.mix_batch_id.id == batch.id)
        self.assertTrue(mix_lines)
        self.assertEqual(len(set(mix_lines.mapped('mix_batch_id').ids)), 1)

    def test_04_quantity_rule_enforced_in_sale(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        template.mix_quantity_rule = 'exact'
        template.mix_exact_qty = 24
        variant = template.product_variant_ids[:1]

        order = self._create_sale_order()
        with self.assertRaises(ValidationError):
            order.action_add_mix(template.id, [{'product_id': variant.id, 'quantity': 23}])

    def test_05_edit_mix_without_duplicates(self):
        attribute = self._create_attribute('Size', ['S', 'M', 'L'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids

        order = self._create_sale_order()
        result = order.action_add_mix(template.id, [
            {'product_id': variants[0].id, 'quantity': 10},
            {'product_id': variants[1].id, 'quantity': 20},
        ])
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])

        # Modify v0, zero v1, add v2.
        order.action_update_mix(batch.id, [
            {'product_id': variants[0].id, 'quantity': 5},
            {'product_id': variants[1].id, 'quantity': 0},
            {'product_id': variants[2].id, 'quantity': 15},
        ])

        variant_lines = order.order_line.filtered(
            lambda line: line.mix_batch_id.id == batch.id and line.display_type != 'line_section'
        )
        self.assertEqual(len(variant_lines), 2)
        by_product = {line.product_id.id: line.product_uom_qty for line in variant_lines}
        self.assertEqual(by_product[variants[0].id], 5)
        self.assertEqual(by_product[variants[2].id], 15)
        self.assertNotIn(variants[1].id, by_product)

    def test_06_multi_company_reject(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variant = template.product_variant_ids[:1]

        order_a = self._create_sale_order()
        result = order_a.action_add_mix(template.id, [{'product_id': variant.id, 'quantity': 10}])
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])

        company_b = self._make_company('Company B')
        order_b = self._create_sale_order(company_id=company_b.id)
        with self.assertRaises(UserError):
            order_b.action_update_mix(batch.id, [{'product_id': variant.id, 'quantity': 5}])

    def test_07_price_comes_from_pricelist(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids

        pricelist = self.env['product.pricelist'].create({'name': 'Test Pricelist'})
        self.env['product.pricelist.item'].create({
            'pricelist_id': pricelist.id,
            'applied_on': '1_product',
            'product_tmpl_id': template.id,
            'compute_price': 'fixed',
            'fixed_price': 75.0,
        })

        order = self._create_sale_order(pricelist=pricelist)
        result = order.action_add_mix(template.id, [
            {'product_id': variant.id, 'quantity': 5} for variant in variants
        ])
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        variant_lines = order.order_line.filtered(
            lambda line: line.mix_batch_id.id == batch.id and line.display_type != 'line_section'
        )
        for line in variant_lines:
            self.assertEqual(line.price_unit, 75.0)
