from odoo.tests.common import TransactionCase


class TestProductMixPackMatrix(TransactionCase):
    """Backend tests for the matrix metadata / dynamic filtering payloads.

    The matrix UI itself is covered by a manual QA checklist; these tests lock
    the data contract the UI relies on: attribute structure, enriched variants
    and order-independent server-side filtering.
    """

    def _create_attribute(self, name, value_names):
        return self.env['product.attribute'].create({
            'name': name,
            'create_variant': 'always',
            'value_ids': [(0, 0, {'name': value}) for value in value_names],
        })

    def _create_template(self, attributes):
        lines = []
        for attribute, values in attributes:
            lines.append((0, 0, {
                'attribute_id': attribute.id,
                'value_ids': [(6, 0, values.ids)],
            }))
        return self.env['product.template'].create({
            'name': 'Matrix Product',
            'type': 'consu',
            'mix_enabled': True,
            'attribute_line_ids': lines,
        })

    def _build_3_attr_template(self):
        color = self._create_attribute('Color', ['Black', 'White'])
        size = self._create_attribute('Size', ['S', 'M'])
        material = self._create_attribute('Material', ['Cotton', 'Polyester'])
        template = self._create_template([
            (color, color.value_ids),
            (size, size.value_ids),
            (material, material.value_ids),
        ])
        return template, color, size, material

    def test_01_matrix_attributes_structure(self):
        template, color, size, material = self._build_3_attr_template()
        data = template.get_mix_matrix_data()

        self.assertEqual([a['name'] for a in data['attributes']], ['Color', 'Size', 'Material'])
        self.assertEqual(len(data['attributes']), 3)
        self.assertEqual(
            [v['name'] for v in data['attributes'][0]['values']],
            ['Black', 'White'],
        )
        self.assertEqual(len(data['variants']), 8)  # 2 x 2 x 2

        variant = data['variants'][0]
        self.assertEqual(len(variant['attribute_values']), 3)
        for key in ('id', 'display_name', 'default_code', 'barcode', 'free_qty', 'uom_id'):
            self.assertIn(key, variant)
        # attribute values carry their attribute id for the matrix lookup
        self.assertEqual(
            set(value['attribute_id'] for value in variant['attribute_values']),
            {color.id, size.id, material.id},
        )

    def test_02_filter_result_order_independent(self):
        template, color, size, material = self._build_3_attr_template()
        black = color.value_ids.filtered(lambda v: v.name == 'Black')
        m = size.value_ids.filtered(lambda v: v.name == 'M')
        cotton = material.value_ids.filtered(lambda v: v.name == 'Cotton')

        ids_a = [v['id'] for v in template.get_mix_variants_data(False, [black.id, m.id, cotton.id])]
        ids_b = [v['id'] for v in template.get_mix_variants_data(False, [cotton.id, black.id, m.id])]

        self.assertEqual(sorted(ids_a), sorted(ids_b))
        self.assertEqual(len(ids_a), 1)  # exactly Black + M + Cotton

    def test_03_filter_impossible_combination_empty(self):
        template, color, size, material = self._build_3_attr_template()
        black = color.value_ids.filtered(lambda v: v.name == 'Black')
        white = color.value_ids.filtered(lambda v: v.name == 'White')

        result = template.get_mix_variants_data(False, [black.id, white.id])
        self.assertEqual(result, [])

    def test_04_no_filter_returns_all_variants(self):
        template, color, size, material = self._build_3_attr_template()
        result = template.get_mix_variants_data(False, [])
        self.assertEqual(len(result), 8)

    def test_05_quantity_rule_payload(self):
        template, color, size, material = self._build_3_attr_template()
        template.write({
            'mix_quantity_rule': 'exact',
            'mix_exact_qty': 30,
            'mix_multiple_qty': 6,
        })
        rule = template.get_mix_matrix_data()['quantity_rule']
        self.assertEqual(rule['rule'], 'exact')
        self.assertEqual(rule['exact_qty'], 30)
        self.assertEqual(rule['multiple_qty'], 6)
        for key in ('min_qty', 'max_qty'):
            self.assertIn(key, rule)

    def test_06_regression_list_payload_shape(self):
        """get_mix_variants_data keeps returning a plain list (additive keys)."""
        template, color, size, material = self._build_3_attr_template()
        data = template.get_mix_variants_data()
        self.assertIsInstance(data, list)
        self.assertEqual(len(data), 8)
        self.assertTrue(all('free_qty' in item for item in data))

    def test_07_attributes_data_light_payload(self):
        """get_mix_attributes_data returns the picker payload WITHOUT variants."""
        template, color, size, material = self._build_3_attr_template()
        data = template.get_mix_attributes_data()
        self.assertEqual([a['name'] for a in data['attributes']], ['Color', 'Size', 'Material'])
        self.assertNotIn('variants', data)
        self.assertEqual(data['quantity_rule']['rule'], 'free')
        # each attribute carries its create_variant flag for the picker
        self.assertTrue(all(a['create_variant'] == 'always' for a in data['attributes']))

    def test_08_resolve_variant_exact(self):
        template, color, size, material = self._build_3_attr_template()
        black = color.value_ids.filtered(lambda v: v.name == 'Black')
        m = size.value_ids.filtered(lambda v: v.name == 'M')
        cotton = material.value_ids.filtered(lambda v: v.name == 'Cotton')

        resolved = template.resolve_mix_variant([black.id, m.id, cotton.id])
        self.assertTrue(resolved)
        self.assertEqual(resolved['display_name'], 'Matrix Product (Black, M, Cotton)')

        # the resolved variant really is the matching product
        variant = self.env['product.product'].browse(resolved['id'])
        self.assertEqual(
            set(variant.product_template_attribute_value_ids.mapped('product_attribute_value_id').ids),
            {black.id, m.id, cotton.id},
        )

    def test_09_resolve_variant_incomplete_selection(self):
        template, color, size, material = self._build_3_attr_template()
        black = color.value_ids.filtered(lambda v: v.name == 'Black')
        m = size.value_ids.filtered(lambda v: v.name == 'M')
        # missing the material value
        self.assertFalse(template.resolve_mix_variant([black.id, m.id]))

    def test_10_resolve_variant_impossible_combination(self):
        template, color, size, material = self._build_3_attr_template()
        black = color.value_ids.filtered(lambda v: v.name == 'Black')
        white = color.value_ids.filtered(lambda v: v.name == 'White')
        m = size.value_ids.filtered(lambda v: v.name == 'M')
        cotton = material.value_ids.filtered(lambda v: v.name == 'Cotton')
        # Black + White is impossible for the Color attribute
        self.assertFalse(template.resolve_mix_variant([black.id, white.id, m.id, cotton.id]))
