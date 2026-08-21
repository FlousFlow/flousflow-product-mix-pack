# Flous Flow Product Mix & Pack (Odoo 19)

A **variant mix** groups several real `product.product` variants of the same
`product.template` under a metadata-only "batch", with quantity rules that must
be satisfied before the mix can be confirmed.

- **Attribute-driven picker** — select variants by attribute values, one
  dropdown per attribute, instead of a long variant list.
- **Sale Order** — grouped section + one line per variant, linked by
  `mix_batch_id`.
- **Stock** — automatic delivery inheritance + "Add Mix" on standalone
  transfers (availability per source location).
- **Invoice** — automatic inheritance + "Add Mix" on direct invoices; the PDF
  collapses each mix into a single line while the per-variant lines stay in the
  database for correct accounting.
- **Returns** — traceability of `mix_batch_id` on reverse moves + Returns smart
  button and summary.

The mix is pure metadata — it never creates its own stock, never makes the
template stockable by itself and never creates new variants.

## Installation

```sh
git clone git@github.com:FlousFlow/flousflow-product-mix-pack.git
# add the cloned repository (its parent directory) to your Odoo addons_path
# then install the "Flous Flow Product Mix & Pack" module
```

Full documentation lives in `flousflow_product_mix_pack/README.md`.

## License

LGPL-3
