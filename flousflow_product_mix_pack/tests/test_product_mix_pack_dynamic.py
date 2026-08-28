from odoo.tests.common import TransactionCase


class TestProductMixPackDynamic(TransactionCase):
    """The mix configurator must handle *dynamic* attributes like the native
    Odoo configurator: picking a combination that has no existing variant yet
    creates the ``product.product`` on demand (following Odoo's rules)."""

    def _create_attribute(self, name, value_names, create_variant='dynamic'):
        return self.env['product.attribute'].create({
            'name': name,
            'create_variant': create_variant,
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
            'name': 'Dynamic Mix Product',
            'type': 'consu',
            'mix_enabled': mix_enabled,
            'attribute_line_ids': lines,
        })

    def _create_sale_order(self):
        partner = self.env['res.partner'].create({'name': 'Test Customer'})
        return self.env['sale.order'].create({'partner_id': partner.id})

    def test_01_dynamic_variant_created_on_resolve(self):
        attribute = self._create_attribute('Color', ['Black', 'White'])
        template = self._create_template([(attribute, attribute.value_ids)])
        self.assertEqual(len(template.product_variant_ids), 0)
        black = attribute.value_ids.filtered(lambda v: v.name == 'Black')
        payload = template.resolve_mix_variant([black.id])
        self.assertTrue(payload, "resolve_mix_variant should create and return the variant")
        variant = self.env['product.product'].browse(payload['id'])
        self.assertTrue(variant.exists())
        self.assertEqual(variant.product_tmpl_id.id, template.id)
        self.assertEqual(
            set(variant.product_template_attribute_value_ids.mapped('product_attribute_value_id').ids),
            {black.id},
        )
        self.assertIn(variant.id, template.product_variant_ids.ids)

    def test_02_resolve_is_idempotent(self):
        attribute = self._create_attribute('Color', ['Red', 'Blue'])
        template = self._create_template([(attribute, attribute.value_ids)])
        red = attribute.value_ids.filtered(lambda v: v.name == 'Red')
        first = template.resolve_mix_variant([red.id])
        second = template.resolve_mix_variant([red.id])
        self.assertTrue(first and second)
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(len(template.product_variant_ids), 1)

    def test_03_dynamic_variant_flows_into_sale_order_mix(self):
        attribute = self._create_attribute('Color', ['Green', 'Yellow'])
        template = self._create_template([(attribute, attribute.value_ids)])
        green = attribute.value_ids.filtered(lambda v: v.name == 'Green')
        payload = template.resolve_mix_variant([green.id])
        self.assertTrue(payload)
        variant = self.env['product.product'].browse(payload['id'])
        order = self._create_sale_order()
        result = order.action_add_mix(template.id, [{'product_id': variant.id, 'quantity': 10}])
        batch = self.env['product.mix.batch'].browse(result['mix_batch_id'])
        mix_lines = order.order_line.filtered(lambda line: line.mix_batch_id.id == batch.id)
        variant_lines = mix_lines.filtered(lambda line: line.display_type != 'line_section')
        self.assertEqual(len(variant_lines), 1)
        self.assertEqual(variant_lines.product_id.id, variant.id)
        self.assertEqual(variant_lines.product_uom_qty, 10)

    def test_04_incomplete_selection_returns_false(self):
        color = self._create_attribute('Color', ['Black', 'White'])
        size = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(color, color.value_ids), (size, size.value_ids)])
        black = color.value_ids.filtered(lambda v: v.name == 'Black')
        self.assertFalse(template.resolve_mix_variant([]))
        self.assertFalse(template.resolve_mix_variant([black.id]))

    def test_05_no_variant_attribute_does_not_block_creation(self):
        color = self._create_attribute('Color', ['Black'], create_variant='dynamic')
        size = self._create_attribute('Size', ['S'], create_variant='no_variant')
        template = self._create_template([(color, color.value_ids), (size, size.value_ids)])
        black = color.value_ids.filtered(lambda v: v.name == 'Black')
        payload = template.resolve_mix_variant([black.id])
        self.assertTrue(payload)
        variant = self.env['product.product'].browse(payload['id'])
        self.assertEqual(
            set(variant.product_template_attribute_value_ids.mapped('product_attribute_value_id').ids),
            {black.id},
        )

    def test_06_non_dynamic_template_still_returns_false_for_missing_variant(self):
        attribute = self._create_attribute('Color', ['Black', 'White'], create_variant='always')
        template = self._create_template([(attribute, attribute.value_ids)])
        white = attribute.value_ids.filtered(lambda v: v.name == 'White')
        self.assertTrue(len(template.product_variant_ids) == 2)
        white_variant = template.product_variant_ids.filtered(
            lambda v: white.id in v.product_template_attribute_value_ids.mapped(
                'product_attribute_value_id').ids
        )
        white_variant.active = False
        self.assertFalse(template.resolve_mix_variant([white.id]))
