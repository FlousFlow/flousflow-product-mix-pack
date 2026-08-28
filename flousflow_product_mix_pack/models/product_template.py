from odoo import api, fields, models, _


MIX_QUANTITY_RULE_SELECTION = [
    ('free', 'Free'),
    ('exact', 'Exact Quantity'),
    ('min', 'Minimum Quantity'),
    ('max', 'Maximum Quantity'),
    ('min_max', 'Min & Max'),
    ('multiple', 'Multiple Of'),
]


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    mix_enabled = fields.Boolean(
        string=_('Enable Variant Mix'),
        default=False,
        tracking=True,
        help=_(
            "When enabled, this product becomes eligible for a variant mix: a "
            "grouping of its existing variants that never creates new stock "
            "nor new variants. When disabled, the product behaves exactly like "
            "a standard Odoo product."
        ),
    )
    mix_quantity_rule = fields.Selection(
        selection=MIX_QUANTITY_RULE_SELECTION,
        string=_('Mix Quantity Rule'),
        default='free',
        required=True,
        help=_(
            "Rule applied to the total quantity of a mix before it can be "
            "confirmed."
        ),
    )
    mix_exact_qty = fields.Float(
        string=_('Exact Qty'),
        default=24.0,
        digits='Product Unit',
        help=_("Required only when the quantity rule is 'Exact Quantity'."),
    )
    mix_min_qty = fields.Float(
        string=_('Minimum Qty'),
        digits='Product Unit',
        help=_("Required when the quantity rule is 'Minimum Quantity' or 'Min & Max'."),
    )
    mix_max_qty = fields.Float(
        string=_('Maximum Qty'),
        digits='Product Unit',
        help=_("Required when the quantity rule is 'Maximum Quantity' or 'Min & Max'."),
    )
    mix_multiple_qty = fields.Float(
        string=_('Multiple Qty'),
        default=1.0,
        digits='Product Unit',
        help=_("Required when the quantity rule is 'Multiple Of'."),
    )

    def get_single_product_variant(self):
        """Open the mix configurator instead of the native configurator for
        mix-enabled products.

        Returning ``{'mode': 'mix'}`` makes the sale order line widget take the
        custom mix path; it also takes precedence over the `sale_product_matrix`
        ``mode`` so a mix product is never shown as a grid.
        """
        if self.mix_enabled:
            return {'mode': 'mix'}
        return super().get_single_product_variant()

    def _mix_variant_payload(self, variant, location):
        """Shared enrichment for one variant (used by list and matrix modes).

        The extra keys are additive (they never change the existing payload
        structure), so earlier callers keep working unchanged.
        """
        available = variant.free_qty
        if location:
            available = self.env['stock.quant']._get_available_quantity(variant, location)
        return {
            'id': variant.id,
            'display_name': variant.display_name,
            'default_code': variant.default_code or '',
            'barcode': variant.barcode or '',
            'free_qty': available,
            'uom_id': variant.uom_id.id,
            'attribute_values': [
                {
                    'attribute_id': ptav.attribute_id.id,
                    'attribute_name': ptav.attribute_id.name,
                    'value_id': ptav.product_attribute_value_id.id,
                    'value_name': ptav.name,
                }
                for ptav in variant.product_template_attribute_value_ids
            ],
        }

    def get_mix_variants_data(self, location_id=False, filter_value_ids=False):
        """Return the selectable variants for the mix configurator.

        When ``location_id`` is given, the available quantity is computed from
        that location (used by the transfer flow); otherwise the global
        free-to-use quantity is returned (used by the sale flow).

        ``filter_value_ids`` (list of ``product.attribute.value`` ids)
        optionally restricts the result to the variants containing all of
        those values — used by the matrix dynamic filtering so the backend
        does the domain filtering instead of the frontend.
        """
        self.ensure_one()
        location = self.env['stock.location'].browse(location_id) if location_id else self.env['stock.location']
        variants = self.product_variant_ids
        if filter_value_ids:
            wanted = set(filter_value_ids)
            variants = variants.filtered(
                lambda variant: wanted.issubset(
                    set(variant.product_template_attribute_value_ids.mapped('product_attribute_value_id').ids)
                )
            )
        return [self._mix_variant_payload(variant, location) for variant in variants]

    def get_mix_matrix_data(self, location_id=False, filter_value_ids=False):
        """Return everything the matrix/list configurator needs in one call.

        Kept in the same service layer so the frontend never re-derives the
        attribute structure on its own. The result is order-independent with
        respect to how Row/Column/Filter attributes are picked (the frontend
        only reorders rows/columns, it never changes the payload).
        """
        self.ensure_one()
        attributes = []
        for line in self.attribute_line_ids:
            attributes.append({
                'id': line.attribute_id.id,
                'name': line.attribute_id.name,
                'values': [
                    {'id': value.id, 'name': value.name}
                    for value in line.value_ids
                ],
            })
        return {
            'attributes': attributes,
            'variants': self.get_mix_variants_data(location_id, filter_value_ids),
            'quantity_rule': {
                'rule': self.mix_quantity_rule,
                'exact_qty': self.mix_exact_qty,
                'min_qty': self.mix_min_qty,
                'max_qty': self.mix_max_qty,
                'multiple_qty': self.mix_multiple_qty,
            },
        }

    def get_mix_attributes_data(self):
        """Return the attribute structure + quantity rule for the
        attribute-picker configurator.

        This payload is intentionally light (no variant list) so the picker
        stays fast even for products with hundreds of variants — the frontend
        resolves one variant at a time via :meth:`resolve_mix_variant`.
        """
        self.ensure_one()
        attributes = []
        for line in self.attribute_line_ids:
            attributes.append({
                'id': line.attribute_id.id,
                'name': line.attribute_id.name,
                'create_variant': line.attribute_id.create_variant,
                'values': [
                    {'id': value.id, 'name': value.name}
                    for value in line.value_ids
                ],
            })
        return {
            'attributes': attributes,
            'quantity_rule': {
                'rule': self.mix_quantity_rule,
                'exact_qty': self.mix_exact_qty,
                'min_qty': self.mix_min_qty,
                'max_qty': self.mix_max_qty,
                'multiple_qty': self.mix_multiple_qty,
            },
        }

    def resolve_mix_variant(self, attribute_value_ids, location_id=False):
        """Resolve the single variant matching a full attribute selection.

        ``attribute_value_ids`` is a list of ``product.attribute.value`` ids
        (one per attribute line). Values of ``no_variant`` attributes are
        ignored for resolution (they do not differentiate variants). Returns
        the enriched variant payload (same shape as the items returned by
        :meth:`get_mix_variants_data`) or ``False`` when the selection is
        incomplete or no variant matches that exact combination.

        When no existing variant matches, the variant is **created on demand**
        for templates with dynamic attributes, reusing the native Odoo
        ``_create_product_variant`` entry point (which enforces the standard
        rules: dynamic-only creation, possible combination, archived-variant
        reactivation, no duplicates). Non-dynamic templates keep the previous
        behaviour and simply return ``False``.
        """
        self.ensure_one()
        selected_ids = set(attribute_value_ids or [])
        variant_attribute_ids = self.attribute_line_ids.filtered(
            lambda line: line.attribute_id.create_variant != 'no_variant'
        ).attribute_id.ids
        relevant_ids = set(
            self.env['product.attribute.value'].browse(list(selected_ids))
            .filtered(lambda value: value.attribute_id.id in variant_attribute_ids)
            .ids
        )
        if not relevant_ids or len(relevant_ids) != len(variant_attribute_ids):
            return False
        location = self.env['stock.location'].browse(location_id) if location_id else self.env['stock.location']
        for variant in self.product_variant_ids:
            variant_value_ids = set(
                variant.product_template_attribute_value_ids.mapped('product_attribute_value_id').ids
            )
            if variant_value_ids == relevant_ids:
                return self._mix_variant_payload(variant, location)
        # On-demand creation for dynamic attributes, following the exact same
        # rules as the native Odoo configurator (``_create_product_variant``):
        #   * only templates with at least one ``dynamic`` attribute can
        #     create a variant here (otherwise we keep the previous behaviour
        #     and return False);
        #   * the combination must be possible (exclusions are respected);
        #   * an existing (even archived) matching variant is reused, never
        #     duplicated.
        if not self.has_dynamic_attributes():
            return False
        combination = self.env['product.template.attribute.value'].search([
            ('product_tmpl_id', '=', self.id),
            ('product_attribute_value_id', 'in', list(relevant_ids)),
        ])
        # Fill unconfigured no_variant attribute lines with their first active
        # value — the possibility check needs them even though they do not
        # differentiate variants (same behaviour as the native controller).
        unconfigured_ptals = (
            self.valid_product_template_attribute_line_ids - combination.attribute_line_id
        ).filtered(lambda ptal: ptal.attribute_id.display_type != 'multi')
        combination += unconfigured_ptals.mapped(
            lambda ptal: ptal.product_template_value_ids._only_active()[:1]
        )
        variant = self._create_product_variant(combination)
        if not variant:
            return False
        return self._mix_variant_payload(variant, location)
