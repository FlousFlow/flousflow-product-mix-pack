from psycopg2 import IntegrityError

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase


class TestProductMixPack(TransactionCase):

    def _create_attribute(self, name, value_names):
        return self.env['product.attribute'].create({
            'name': name,
            'create_variant': 'always',
            'value_ids': [(0, 0, {'name': value}) for value in value_names],
        })

    def _create_template(self, attributes, mix_enabled=True, company_id=False):
        lines = []
        for attribute, values in attributes:
            lines.append((0, 0, {
                'attribute_id': attribute.id,
                'value_ids': [(6, 0, values.ids)],
            }))
        vals = {
            'name': 'Mix Product',
            'type': 'consu',
            'mix_enabled': mix_enabled,
            'attribute_line_ids': lines,
        }
        if company_id:
            vals['company_id'] = company_id
        return self.env['product.template'].create(vals)

    def _create_batch(self, template, **kwargs):
        vals = {'product_tmpl_id': template.id}
        vals.update(kwargs)
        return self.env['product.mix.batch'].create(vals)

    def _make_company(self, name):
        """Create a company robustly in this environment.

        Some installed modules add required NOT NULL columns to
        ``res.company`` (e.g. ``security_lead``) that may not be present in the
        loaded model. Fill the ones that exist and relax the orphan columns.
        """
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

    def test_01_product_without_mix_enabled(self):
        """A product with mix_enabled=False keeps standard Odoo behaviour."""
        product = self.env['product.template'].create({
            'name': 'Plain Product',
            'type': 'consu',
        })
        self.assertFalse(product.mix_enabled)
        self.assertEqual(product.mix_quantity_rule, 'free')
        # Standard variant creation is untouched.
        self.assertTrue(product.product_variant_ids)

    def test_02_batch_with_5_attributes_and_3_variants(self):
        """5 attributes (2 values each = 32 variants); pick 3 in a mix."""
        attributes = [
            self._create_attribute('Attr %s' % i, ['Val %sa' % i, 'Val %sb' % i])
            for i in range(1, 6)
        ]
        template = self._create_template([(attr, attr.value_ids) for attr in attributes])
        self.assertEqual(len(template.product_variant_ids), 32)

        batch = self._create_batch(template)
        variants = template.product_variant_ids[:3]
        for variant in variants:
            self.env['product.mix.batch.line'].create({
                'mix_batch_id': batch.id,
                'product_id': variant.id,
                'quantity': 5,
            })
        self.assertEqual(batch.total_qty, 15)
        batch.action_confirm()
        self.assertEqual(batch.state, 'confirmed')

    def test_03_exact_quantity_rule(self):
        """Exact Qty = 24: 23 is rejected, 24 is accepted."""
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variant = template.product_variant_ids[:1]

        batch = self._create_batch(template, quantity_rule='exact', exact_qty=24)
        line = self.env['product.mix.batch.line'].create({
            'mix_batch_id': batch.id,
            'product_id': variant.id,
            'quantity': 23,
        })
        with self.assertRaises(ValidationError):
            batch._validate_mix()

        line.quantity = 24
        batch._validate_mix()  # no error expected

    def test_04_multiple_of_rule(self):
        """Multiple Of = 12 accepts 12/24/36 and rejects 15."""
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variant = template.product_variant_ids[:1]

        batch = self._create_batch(template, quantity_rule='multiple', multiple_qty=12)
        line = self.env['product.mix.batch.line'].create({
            'mix_batch_id': batch.id,
            'product_id': variant.id,
            'quantity': 12,
        })
        for quantity in (12, 24, 36):
            line.quantity = quantity
            batch._validate_mix()

        line.quantity = 15
        with self.assertRaises(ValidationError):
            batch._validate_mix()

    def test_05_duplicate_variant_constraint(self):
        """The same variant cannot appear twice in the same mix."""
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        variant = template.product_variant_ids[:1]

        batch = self._create_batch(template)
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            self.env['product.mix.batch.line'].create([
                {'mix_batch_id': batch.id, 'product_id': variant.id, 'quantity': 1},
                {'mix_batch_id': batch.id, 'product_id': variant.id, 'quantity': 2},
            ])

    def test_06_multi_company_reject(self):
        """A mix cannot reference a variant belonging to another company."""
        attribute = self._create_attribute('Size', ['S', 'M'])
        template_a = self._create_template([(attribute, attribute.value_ids)])

        company_b = self._make_company('Company B')
        template_b = self._create_template(
            [(attribute, attribute.value_ids)], company_id=company_b.id,
        )
        product_b = template_b.product_variant_ids[:1]
        self.assertEqual(product_b.company_id, company_b)

        batch = self._create_batch(template_a)  # company = self.env.company
        with self.assertRaises(UserError):
            self.env['product.mix.batch.line'].create({
                'mix_batch_id': batch.id,
                'product_id': product_b.id,
                'quantity': 1,
            })

    def test_07_variant_not_belonging_to_template(self):
        """The variant must belong to the same product.template as the batch."""
        attribute = self._create_attribute('Size', ['S', 'M'])
        template = self._create_template([(attribute, attribute.value_ids)])
        other_template = self.env['product.template'].create({
            'name': 'Other Product',
            'type': 'consu',
        })
        other_variant = other_template.product_variant_ids[:1]

        batch = self._create_batch(template)
        self.env['product.mix.batch.line'].create({
            'mix_batch_id': batch.id,
            'product_id': other_variant.id,
            'quantity': 1,
        })
        with self.assertRaises(ValidationError):
            batch._validate_mix()
