from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase


class TestProductMixPackInvoice(TransactionCase):

    def _create_attribute(self, name, value_names):
        return self.env['product.attribute'].create({
            'name': name,
            'create_variant': 'always',
            'value_ids': [(0, 0, {'name': value}) for value in value_names],
        })

    def _create_template(self, attributes, mix_enabled=True, list_price=100.0):
        lines = []
        for attribute, values in attributes:
            lines.append((0, 0, {
                'attribute_id': attribute.id,
                'value_ids': [(6, 0, values.ids)],
            }))
        return self.env['product.template'].create({
            'name': 'Mix Product',
            'type': 'consu',
            'list_price': list_price,
            'mix_enabled': mix_enabled,
            'attribute_line_ids': lines,
        })

    def _create_sale_order(self):
        partner = self.env['res.partner'].create({'name': 'Test Customer'})
        return self.env['sale.order'].create({'partner_id': partner.id})

    def _create_invoice(self):
        partner = self.env['res.partner'].create({'name': 'Test Customer'})
        journal = self.env['account.journal'].search([('type', '=', 'sale')], limit=1)
        return self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': partner.id,
            'journal_id': journal.id,
        })

    def test_01_sale_invoice_inherits_mix(self):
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
        invoice = order._create_invoices()

        lines = invoice.invoice_line_ids.filtered(
            lambda l: l.mix_batch_id.id == batch.id and l.display_type != 'line_section'
        )
        self.assertEqual(len(lines), 2)
        self.assertEqual(set(lines.mapped('product_id').ids), set(variants.ids))
        self.assertEqual(sum(lines.mapped('quantity')), 10)

    def test_02_mix_batch_flows_to_invoice_lines(self):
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
        invoice = order._create_invoices()

        lines = invoice.invoice_line_ids.filtered(lambda l: l.product_id)
        self.assertTrue(lines)
        self.assertEqual(len(set(lines.mapped('mix_batch_id').ids)), 1)
        self.assertEqual(lines.mapped('mix_batch_id').id, batch.id)

    def test_03_direct_invoice_add_mix(self):
        attributes = [
            self._create_attribute('Attr %s' % i, ['V%sa' % i, 'V%sb' % i])
            for i in range(1, 6)
        ]
        template = self._create_template([(attr, attr.value_ids) for attr in attributes])
        variants = template.product_variant_ids[:3]

        invoice = self._create_invoice()
        result = invoice.action_add_mix(
            template.id,
            [{'product_id': variant.id, 'quantity': 4} for variant in variants],
        )
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        lines = invoice.invoice_line_ids.filtered(
            lambda l: l.mix_batch_id.id == batch.id and l.display_type != 'line_section'
        )
        self.assertEqual(len(lines), 3)
        self.assertEqual(set(lines.mapped('product_id').ids), set(variants.ids))
        self.assertEqual(sum(lines.mapped('quantity')), 12)

    def test_04_direct_invoice_creates_no_stock_move(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids

        invoice = self._create_invoice()
        result = invoice.action_add_mix(
            template.id,
            [{'product_id': variant.id, 'quantity': 5} for variant in variants],
        )
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        moves = self.env['stock.move'].search([('mix_batch_id', '=', batch.id)])
        self.assertFalse(moves)

    def test_05_price_from_standard_mechanism(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)], list_price=100.0)
        variant = template.product_variant_ids[:1]

        invoice = self._create_invoice()
        result = invoice.action_add_mix(template.id, [{'product_id': variant.id, 'quantity': 2}])
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        line = invoice.invoice_line_ids.filtered(
            lambda l: l.mix_batch_id.id == batch.id and l.display_type != 'line_section'
        )
        expected_price = variant._get_tax_included_unit_price(
            invoice.company_id,
            invoice.currency_id,
            invoice.date,
            'sale',
            fiscal_position=invoice.fiscal_position_id,
            product_uom=variant.uom_id,
        )
        self.assertEqual(line.price_unit, expected_price)

    def test_06_edit_mix_on_draft_invoice(self):
        attribute = self._create_attribute('Size', ['S', 'M', 'L'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids

        invoice = self._create_invoice()
        result = invoice.action_add_mix(template.id, [
            {'product_id': variants[0].id, 'quantity': 10},
            {'product_id': variants[1].id, 'quantity': 20},
        ])
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])

        invoice.action_update_mix(batch.id, [
            {'product_id': variants[0].id, 'quantity': 5},
            {'product_id': variants[1].id, 'quantity': 0},
            {'product_id': variants[2].id, 'quantity': 15},
        ])

        lines = invoice.invoice_line_ids.filtered(
            lambda l: l.mix_batch_id.id == batch.id and l.display_type != 'line_section'
        )
        self.assertEqual(len(lines), 2)
        by_product = {l.product_id.id: l.quantity for l in lines}
        self.assertEqual(by_product[variants[0].id], 5)
        self.assertEqual(by_product[variants[2].id], 15)
        self.assertNotIn(variants[1].id, by_product)

    def test_07_posted_invoice_blocks_edit(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variant = template.product_variant_ids[:1]

        invoice = self._create_invoice()
        result = invoice.action_add_mix(template.id, [{'product_id': variant.id, 'quantity': 10}])
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])

        invoice.action_post()
        self.assertEqual(invoice.state, 'posted')
        with self.assertRaises(UserError):
            invoice.action_update_mix(batch.id, [{'product_id': variant.id, 'quantity': 5}])

    def test_08_multi_company_reject(self):
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variant = template.product_variant_ids[:1]

        invoice = self._create_invoice()
        company_b = self._make_company('Company B')
        batch_b = self.env['product.mix.batch'].create({
            'product_tmpl_id': template.id,
            'company_id': company_b.id,
        })
        with self.assertRaises(UserError):
            invoice.action_update_mix(batch_b.id, [{'product_id': variant.id, 'quantity': 5}])

    def test_09_non_mix_product_standard_invoice(self):
        product = self.env['product.template'].create({
            'name': 'Plain Product',
            'type': 'consu',
            'list_price': 50.0,
        })
        variant = product.product_variant_ids[:1]

        # Direct invoice with a standard line.
        invoice = self._create_invoice()
        line = self.env['account.move.line'].create({
            'move_id': invoice.id,
            'product_id': variant.id,
            'quantity': 2,
            'product_uom_id': variant.uom_id.id,
        })
        self.assertFalse(line.mix_batch_id)
        self.assertEqual(line.product_id.id, variant.id)

        # The mix flow refuses a non-mix template.
        with self.assertRaises(UserError):
            invoice.action_add_mix(product.id, [{'product_id': variant.id, 'quantity': 1}])

    def test_10_direct_invoice_section_and_description(self):
        """A direct-invoice mix gets a section line and a report description."""
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variants = template.product_variant_ids

        invoice = self._create_invoice()
        result = invoice.action_add_mix(template.id, [
            {'product_id': variants[0].id, 'quantity': 2},
            {'product_id': variants[1].id, 'quantity': 1},
        ])
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])

        section = invoice.invoice_line_ids.filtered(
            lambda l: l.mix_batch_id.id == batch.id and l.display_type == 'line_section'
        )
        self.assertEqual(len(section), 1)
        # The report description lists the variants (order-independent parts).
        description = section.get_mix_description()
        self.assertIn('2×', description)
        self.assertIn('1×', description)
        self.assertIn(variants[0].display_name, description)
        self.assertIn(variants[1].display_name, description)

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
