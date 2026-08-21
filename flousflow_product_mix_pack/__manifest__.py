{
    'name': 'Flous Flow Product Mix & Pack',
    'version': '19.0.1.6.0',
    'category': 'Sales/Sales',
    'summary': 'Variant mix & pack: grouping metadata, quantity rules, validation, Sale Order, Stock, Invoice, Returns and attribute-picker UI.',
    'description': """
Flous Flow Product Mix & Pack (Odoo 19).

A variant mix groups several real ``product.product`` variants of the same
``product.template`` under a metadata-only "batch", with quantity rules that
must be satisfied before the mix can be confirmed.

The mix is a pure metadata / grouping layer on top of real variants. It never
creates its own stock, never makes the template stockable by itself and never
creates new variants.

Features:
- ``mix_enabled`` flag and quantity rules (Free / Exact / Min / Max / Min & Max
  / Multiple Of) on ``product.template``.
- ``product.mix.batch`` and ``product.mix.batch.line`` models with server-side
  validation (``_validate_mix``).
- Attribute-driven mix picker: one dropdown per attribute; select values to
  resolve the single matching variant, then add it with a quantity. Scales to
  hundreds of variants without ever rendering a full variant list.
- Sale Order: "Add Mix" / "Edit Mix" configurator; one section line + one real
  ``sale.order.line`` per selected variant, all linked to the same
  ``mix_batch_id``.
- Stock: automatic mix inheritance into deliveries, and "Add Mix" on standalone
  transfers (one ``stock.move`` per variant, availability computed from the
  source location).
- Invoice: automatic inheritance from the sale order, and "Add Mix" on direct
  customer invoices (no stock move created). The invoice PDF collapses each mix
  into a single line while the per-variant lines stay in the database for
  correct accounting.
- Returns: the return wizard preserves the ``mix_batch_id`` on the reverse moves
  (traceability) + a Returns smart button and summary.
- Multi-company safety, security, sequence and automated tests.
""",
    'license': 'LGPL-3',
    'author': 'Flous Flow',
    'website': 'https://flousflow.com',
    'depends': [
        'product',
        'stock',
        'sale',
        'sale_stock',
        'account',
    ],
    'data': [
        'data/sequence.xml',
        'security/ir.model.access.csv',
        'views/product_template_views.xml',
        'views/product_mix_batch_views.xml',
        'views/sale_order_views.xml',
        'views/stock_picking_views.xml',
        'views/account_move_views.xml',
        'reports/report_invoice.xml',
        'reports/sale_report.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'flousflow_product_mix_pack/static/src/js/mix_configurator_dialog.js',
            'flousflow_product_mix_pack/static/src/js/sale_product_field_patch.js',
            'flousflow_product_mix_pack/static/src/js/stock_picking_mix.js',
            'flousflow_product_mix_pack/static/src/js/account_move_mix.js',
            'flousflow_product_mix_pack/static/src/js/mix_configurator_dialog.xml',
            'flousflow_product_mix_pack/static/src/js/stock_picking_mix.xml',
            'flousflow_product_mix_pack/static/src/js/account_move_mix.xml',
            'flousflow_product_mix_pack/static/src/scss/mix_configurator.scss',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
