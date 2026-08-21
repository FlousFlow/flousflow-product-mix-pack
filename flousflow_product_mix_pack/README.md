# Flous Flow Product Mix & Pack — Phase 1–7

## Purpose

A **variant mix** groups several real `product.product` variants of the same
`product.template` under a metadata-only "batch", with quantity rules that must
be satisfied before the mix can be confirmed.

- **Phase 1 (Foundation):** data model, product settings, security, sequence,
  validation logic and automated tests.
- **Phase 2 (Sale Order):** mix configurator on the sale order; grouped
  `sale.order.line` linked to one `mix_batch_id`.
- **Phase 3 (Stock Picking):** automatic delivery inheritance + "Add Mix" on
  standalone transfers.
- **Phase 4 (Invoice):** automatic invoice inheritance + "Add Mix" on direct
  customer invoices (no stock move).
- **Phase 5 (Returns):** the return wizard preserves the `mix_batch_id` on the
  reverse moves (traceability) + a Returns smart button and summary.
- **Phase 6 (Matrix UI):** a List/Matrix toggle in the same configurator —
  rows/columns/filters matrix with server-side filtering, plus list search and
  grouping.
- **Phase 7 (Attribute picker + invoice aggregation):** the configurator was
  replaced by an attribute-driven picker (select attribute values → resolve one
  variant → add it), which scales to hundreds of variants; and the invoice
  report collapses each mix into a single line (the per-variant lines stay in
  the database for correct accounting).

## Architectural Principles (non-negotiable)

- The mix **never** creates its own stock.
- The `product.template` is **never** made stockable by the mix itself.
- The mix is pure **metadata / grouping** over real `product.product` records.
- **No new variants** are ever created by the configurator — only existing
  variants are used.
- **No custom attribute models** (e.g. `mix.color`, `mix.size`). Native Odoo
  attributes (`product.attribute`, `product.attribute.value`,
  `product.template.attribute.line`, `product.template.attribute.value`) are
  used everywhere.
- **No core modification** — only inheritance.
- **No monkey patching** was required (native extension points were sufficient).

## Features (this phase only)

- `product.template.mix_enabled` flag — `False` = 100% standard Odoo behaviour.
- `product.template` quantity rule configuration:
  `Free / Exact / Min / Max / Min & Max / Multiple Of` with the matching
  threshold fields (`mix_exact_qty`, `mix_min_qty`, `mix_max_qty`,
  `mix_multiple_qty`).
- A **Variant Mix** tab on the product form, visible only when
  `mix_enabled = True`.
- `product.mix.batch` (header) and `product.mix.batch.line` (variant lines).
- Server-side validation via the single entry point `_validate_mix()`.
- Multi-company isolation via `check_company` / `_check_company_auto`.
- Unique constraint preventing the same variant twice in one mix.
- `MIX/00001` sequence (multi-company safe).
- `ir.model.access.csv` granting normal internal users (`base.group_user`)
  CRUD access — no extra privileged groups.

### Phase 2 — Sale Order Integration

- Selecting a `mix_enabled = True` product in a Sale Order opens a **simple
  list-mode mix configurator** (variants + quantity per variant).
- Confirm → one `display_type='line_section'` header line + one real
  `sale.order.line` per selected variant, all linked to the same
  `mix_batch_id`.
- **Edit Mix** (the pencil / "تحرير التهيئة" button on any mix line) re-opens the
  configurator with the current values and syncs without duplicates.
- Read-only after the Sale Order is confirmed (server-side guard in addition to
  the native field read-only behaviour).
- Sales smart button on `product.mix.batch`.

### Phase 3 — Stock Picking Integration

- **Sale → Delivery (automatic):** confirming a mix Sale Order inherits the
  variants and quantities into the delivery `stock.move` records, with the same
  `mix_batch_id`. No configurator opens here — it is pure inheritance.
- **Add Mix on a standalone transfer:** an "Add Mix" button (draft/confirmed)
  opens the same list-mode configurator; confirming creates one real
  `stock.move` per selected variant, all linked to one `mix_batch_id`.
- **Availability per location:** the configurator shows the available quantity
  computed from the transfer's source `location_id` (`stock.quant
  ._get_available_quantity`) — not the global stock. Over-requesting is a
  visual warning, not a block (native reservation/backorder behaviour is kept).
- **Edit Mix** before the transfer is done; read-only after `done`.
- Transfers smart button on `product.mix.batch`.

### Phase 4 — Invoice Integration

- **Sale → Invoice (automatic):** creating an invoice from a mix Sale Order
  inherits the variants, quantities, prices and the same `mix_batch_id` into the
  `account.move.line` records (following the standard invoice policy).
- **Add Mix on a direct customer invoice:** an "Add Mix" button (draft) opens the
  same list-mode configurator; confirming creates one real `account.move.line`
  per selected variant, all linked to one `mix_batch_id` — and **never** creates
  any `stock.move`.
- **Edit Mix** while the invoice is draft; read-only after posting.
- Invoices smart button on `product.mix.batch`.

### Phase 5 — Returns Integration

- The standard Return wizard (from a delivered mix) preserves the same
  `mix_batch_id` on the reverse `stock.move` (traceability only — the wizard
  behaviour is unchanged).
- A **Returns** smart button and a read-only **Returns Summary** on
  `product.mix.batch` (original vs returned quantities per variant).

### Phase 6 — Matrix UI (replaced in Phase 7)

> The List/Matrix UI was replaced in **Phase 7** by an attribute-driven picker
> (see below). This section is kept for history.

### Phase 7 — Attribute picker + invoice PDF aggregation

- **Attribute picker:** the configurator now shows one dropdown per attribute
  (Color, Size, …). Pick values → the single matching variant is resolved and
  shown with its availability → enter a quantity → **Add to Mix**. The selected
  variants are listed in a summary (editable / removable). This scales to
  hundreds of variants because no full variant list is ever rendered.
- **Backend:** `get_mix_attributes_data()` (light payload: attributes + rule)
  and `resolve_mix_variant(attribute_value_ids, location_id)` (resolves exactly
  one variant server-side).
- **Invoice PDF aggregation (Method 1):** the invoice keeps the per-variant
  lines in the database (correct revenue / tax / COGS / stock), but the printed
  report shows **one line per mix** — the mix section line with a variant
  summary (`2× Black 38, 1× White 40`) and the total; the variant lines are
  hidden.
- The `apply` payload is unchanged (`[{product_id, quantity}]`) — the
  server-side validation remains the single source of truth.

## Architecture

```
product.template (inherited)
  ├─ mix_enabled
  ├─ mix_quantity_rule (+ threshold fields)
  │
product.mix.batch                 product.mix.batch.line
  ├─ name (MIX/00001)               ├─ mix_batch_id (parent)
  ├─ product_tmpl_id                ├─ company_id (related to parent)
  ├─ company_id                     ├─ product_id (check_company=True)
  ├─ quantity_rule (snapshot)       ├─ product_uom_id (related)
  ├─ exact/min/max/multiple_qty     ├─ quantity
  ├─ total_qty (computed)           ├─ available_qty (related free_qty)
  ├─ state (draft/confirmed/done)   └─ unique(mix_batch_id, product_id)
  ├─ note
  └─ line_ids
```

- `quantity_rule` and its thresholds are **snapshotted** from the template at
  batch creation time, so later template edits do not alter existing batches.
- `total_qty` is computed from the lines.
- `state` is defined now (`draft` / `confirmed` / `done`) for later phases;
  only `draft → confirmed` is wired through `action_confirm()`.

## Installation

```bash
docker exec odoo_clean_web odoo --db_host=db --db_user=odoo --db_password=odoo \
  --http-port=0 -i flousflow_product_mix_pack -d aaa --stop-after-init
```

Upgrade:

```bash
docker exec odoo_clean_web odoo --db_host=db --db_user=odoo --db_password=odoo \
  --http-port=0 -u flousflow_product_mix_pack -d aaa --stop-after-init
```

## Usage (manual)

1. Open a product (`Inventory → Products → Products`).
2. Tick **Enable Variant Mix** (General Information tab).
3. A **Variant Mix** tab appears — choose a quantity rule and thresholds.
4. Open **Inventory → Products → Mix Batches**, create a batch for that product.
5. Add variant lines (quantities per variant).
6. Press **Confirm** — the server validates the mix and moves it to *Confirmed*.

## Technical Notes (Code Inspection Results)

All facts below were verified against the **installed Odoo 19.0 Community
source** inside the container (`/usr/lib/python3/dist-packages/odoo`,
`odoo.release.version_info == (19, 0, 0, 'final')`), not from memory.

1. **`variants_creation_mode` does NOT exist in Odoo 19.** The variants
   creation mode is `product.attribute.create_variant`
   (`always`/`dynamic`/`no_variant` = Instantly/Dynamically/Never). This module
   therefore does not reference `variants_creation_mode`; it uses existing
   variants only.
2. **Confirmed model/field names:**
   - `product.attribute`: `create_variant`, `active`, `value_ids`.
   - `product.attribute.value`.
   - `product.template.attribute.line`: `attribute_id`, `value_ids`,
     `product_tmpl_id`.
   - `product.template.attribute.value` (PTAV): `product_attribute_value_id`,
     `attribute_line_id`, `ptav_active`, `ptav_product_variant_ids`.
   - `product.template`: `attribute_line_ids`,
     `valid_product_template_attribute_line_ids`, `product_variant_ids`,
     `is_product_variant`, `company_id`, `uom_id`.
   - `product.product`: `product_tmpl_id`,
     `product_template_attribute_value_ids`, `company_id`, `active`, `uom_id`,
     `_is_variant_possible()`.
3. **Available quantity** uses the native `stock` computed field
   `product.product.free_qty` (via a related field) — no quantity logic was
   reinvented. This is why `stock` is a dependency.
4. **`_sql_constraints` is gone in Odoo 19.** The unique
   `(mix_batch_id, product_id)` rule is declared with
   `models.Constraint('unique(mix_batch_id, product_id)', message)` (see
   `odoo/orm/table_objects.py`, pattern used by `base/models/res_bank.py`).
5. **Multi-company** uses the native `check_company=True` +
   `_check_company_auto = True` mechanism (same pattern as
   `sale.order.line`: `company_id` related to the parent, `product_id` with
   `check_company=True`). The check raises `UserError` on crossover.
6. **Variant belonging/validity** is checked with
   `product.product._is_variant_possible()` (native combination validator) plus
   an explicit `product_tmpl_id` equality check and an `active` check.
7. **View syntax (Odoo 17+ / 19):**
   - Tree views use `<list>`, not `<tree>`.
   - `attrs` / `states` attributes are removed — conditional visibility uses
     direct `invisible="..."` expressions on the node.
   - Statusbar is `widget="statusbar" options="{'clickable': '1'}"` (no
     `statusbar_visible`).
8. **`tracking=True`** requires `mail.thread`; since the batch intentionally
   does **not** inherit `mail.thread` (no chatter in this phase), `tracking`
   was omitted on `product.mix.batch.state`.

### Design decisions / deviations from the brief

- **`views/` folder added** (the requested folder layout omitted it), because
  Section 3 ("Variant Mix tab") and the Definition of Done ("create a mix from
  the Shell/UI") both require basic views. Only simple form/list/search views
  were added — no OWL/JS, no Matrix UI, no smart buttons.
- **`stock` dependency added** because `available_qty` must expose the native
  `free_qty` field, which only exists when `stock` is installed.
- **No `mail.thread` / Chatter** on the batch (explicitly allowed by the brief:
  only add it if genuinely used).
- **`company_id` is related to the parent batch** on the line (canonical
  multi-company pattern), rather than a free-edit field.
- **`_validate_mix` is the single entry point**; `action_confirm()` calls it,
  and tests call it directly.

## Phase 2 — Sale Order Technical Notes

1. **Configurator trigger (Odoo 19 Community):** the native product configurator
   is `SaleOrderLineProductField` (`sale/static/src/js/sale_product_field.js`).
   When a template is selected it calls `product.template.get_single_product_variant()`;
   the result decides the path (`product_id` = single variant, `{}`/`mode=='configurator'`
   = native configurator, `mode=='grid'` = `sale_product_matrix`). This module
   overrides `get_single_product_variant()` to return `{'mode': 'mix'}` for
   `mix_enabled` products, and patches the field widget to intercept
   `_onProductTemplateUpdate` / `onEditConfiguration` for mix products — so a mix
   product never opens the native configurator nor the matrix grid.
2. **Extension point chosen:** patch `SaleOrderLineProductField` (prototype +
   `fieldDependencies` for `is_mix_product` / `mix_batch_id`), the same pattern
   used by `sale_product_matrix`. The configurator is a small OWL dialog
   (`MixConfiguratorDialog`) using the standard `@web/core/dialog/dialog`.
3. **Line creation is server-side and atomic:** `sale.order.action_add_mix()`
   and `action_update_mix()` create/update the batch, run `_validate_mix()` and
   reconcile the grouped `sale.order.line` records in one transaction (a failure
   rolls back everything — no half-created mix).
4. **Prices/taxes are Odoo-native:** each line is created with `product_id` +
   `product_uom_qty`; `name`, `price_unit`, `tax_ids`, `product_uom_id` are
   computed by the standard `sale.order.line` machinery (pricelist, extra price,
   currency, customer, qty, uom). No manual price computation.
5. **Grouping** uses a `display_type='line_section'` header line carrying the
   same `mix_batch_id`, above the variant lines (native Odoo section feature).
6. **Edit semantics:** quantities are updated in place, new variants are added,
   zeroed variants are removed, and the batch unique constraint prevents
   duplicates.
7. **Read-only after confirm:** server-side guard rejects `action_add_mix` /
   `action_update_mix` when `state not in ('draft', 'sent')`; the native field
   widget is already read-only on locked orders.
8. **Multi-company:** `mix_batch_id` follows the order company; `action_update_mix`
   rejects a batch from another company (`UserError`).

## Phase 3 — Stock Technical Notes

1. **Inheritance point (sale → delivery):** `sale_stock` turns a sale line into
   a `stock.move` via procurement. `stock.rule._get_stock_move_values` only
   copies fields listed by `stock.rule._get_custom_move_fields()` (a hook that
   returns `[]` by default; `sale_stock` adds `sale_line_id` etc.). This module
   adds `mix_batch_id` to that hook **and** to `sale.order.line
   ._prepare_procurement_values()` — so the mix batch flows to every move
   without touching the core.
2. **`product.template.type` in Odoo 19** has no `'product'` value — it is
   `consu` (Goods) / `service` / `combo`. A storable product is `type='consu'`
   **plus** `is_storable=True` (field added by `stock`).
3. **`stock.move` has no `name` field** in Odoo 19 (`_rec_name` is `reference`;
   `description_picking` is computed). Move creation sets `picking_id`,
   `product_id`, `product_uom_qty`, `product_uom`, `location_id`,
   `location_dest_id`, `company_id` and `mix_batch_id`; `location_id` /
   `location_dest_id` also auto-compute from the picking when omitted.
4. **Availability** uses `stock.quant._get_available_quantity(product, location)`
   directly (the same primitive used by `stock.move._get_available_quantity`).
5. **Extension point for the UI:** the "Add Mix" button is an object button that
   returns an `ir.actions.client` (`tag = flousflow_product_mix_pack
   .picking_mix`); the client action opens the shared `MixConfiguratorDialog`
   and closes itself, which makes the form reload via the native button flow.
6. **Edit / delete are state-aware:** only `draft` moves are updated or removed;
   a `done` / `cancelled` transfer rejects any mix change (`UserError`).

## Phase 4 — Invoice Technical Notes

1. **Inheritance point (sale → invoice):** `sale.order.line._prepare_invoice_line()`
   builds the invoice line values. This module overrides it to add `mix_batch_id`
   (like `_prepare_procurement_values()` for stock). The section header sale line
   also becomes an invoice `line_section` line carrying the same `mix_batch_id`.
2. **`account.move.line` computed fields** (`name`, `price_unit`, `tax_ids`,
   `account_id`, `quantity`, `display_type`) auto-compute from `product_id` +
   `move_id` — so the direct-invoice lines are created with only `move_id`,
   `product_id`, `product_uom_id`, `quantity` and `mix_batch_id`; price/tax come
   from the native `_get_tax_included_unit_price` + `_get_computed_taxes` (pricelist /
   fiscal position / product taxes). No manual pricing or tax logic.
3. **Direct invoice creates no stock:** the service method only writes
   `account.move.line` records; there is no procurement or stock rule involved.
4. **UI:** the "Add Mix" object button returns an `ir.actions.client`
   (`tag = flousflow_product_mix_pack.account_move_mix`); the client action reuses
   the shared `MixConfiguratorDialog` (same pattern as Phase 3).
5. **Read-only after posting:** `_check_mix_editable` rejects any mix change when
   `state != 'draft'` (mirrors the native locked journal-entry behaviour).

## Phase 5 — Return Technical Notes

1. **Extension point:** `stock.return.picking.line._prepare_move_default_values()`
   is the hook that builds the reverse-move values; `_process_line` then creates
   the return move with `self.move_id.copy(vals)`. This module overrides the hook
   to add `mix_batch_id` from the original move — the wizard itself is untouched
   (no extra fields or steps).
2. **Return detection:** a return move is any `stock.move` whose
   `origin_returned_move_id` is set (native field). The Returns smart button and
   summary filter `stock.move` on `mix_batch_id` + `origin_returned_move_id != False`.
3. **No new model** was needed: `stock.move.mix_batch_id` (already added in
   Phase 3) carries the whole return traceability.

## Phase 6 — Matrix UI Technical Notes

1. **Single component, two views:** `MixConfiguratorDialog` keeps one reactive
   `state.quantities` (keyed by `product_id`). List and Matrix both write into
   it, so toggling never loses the selection, and `save(lines)` keeps the exact
   Phase 2 payload (`[{product_id, quantity}]`). No service-layer method was
   touched.
2. **Backend additions (additive only):** `get_mix_variants_data` gained optional
   `filter_value_ids` and per-variant `attribute_values` / `default_code` /
   `barcode` keys; a new `get_mix_matrix_data(location_id, filter_value_ids)`
   returns `{attributes, variants, quantity_rule}`. The new keys are additive —
   earlier callers (Phase 2–5) keep working unchanged.
3. **Attribute mapping:** attributes come from
   `product.template.attribute_line_ids` (`attribute_id` + `value_ids`); a
   variant's values come from `product.product
   .product_template_attribute_value_ids` (PTAV → `product_attribute_value_id`,
   `attribute_id`, `name`). Filtering is on `product.attribute.value` ids and is
   order-independent (a subset check on the variant's value ids).
4. **Matrix semantics:** filters always hold a concrete value (default = first
   value of the attribute), so every cell maps to at most one variant; a cell
   with no matching variant (either an impossible combination or one excluded by
   the current filters) renders disabled. With active filters the disabled set is
   exactly the non-matching combinations — satisfying "show only matching" while
   keeping the grid shape stable.
5. **Performance:** the initial load fetches all variants once to build the grid
   skeleton (needed for the disabled-cell detection); subsequent filter changes
   use server-side domain filtering. For 1-attribute products the matrix renders
   a single column (no Row/Column dropdowns).
6. **OWL (v2) patterns:** `useState` deep reactivity, `useService("orm")` inside
   the dialog, boolean attributes (`t-att-selected`, `t-att-checked`, `t-att-class`
   object syntax), and the standard `Dialog` footer slot. No deprecated OWL v1
   hooks were used.
7. **No new backend model / view / menu:** this phase adds one SCSS file, one JS
   component update, one XML template update and two backend helper methods + a
   test file.

## Tests

Forty-seven automated tests (run on the `test` database) — 7 Phase 1 + 7 Phase 2
+ 8 Phase 3 + 10 Phase 4 + 5 Phase 5 + 10 Phase 6/7:

Phase 1:
1. Product with `mix_enabled = False` keeps standard Odoo behaviour.
2. 5 attributes → create a batch with 3 different variants (success).
3. `Exact Qty = 24`: 23 rejected, 24 accepted.
4. `Multiple Of = 12`: 12/24/36 accepted, 15 rejected.
5. Duplicate variant in one mix → unique constraint (`IntegrityError`).
6. Multi-company: variant from another company → `UserError`.
7. Variant not belonging to the template → `ValidationError`.

Phase 2:
1. Non-mix product → standard behaviour (no mix mode).
2. Mix product with 5 attributes → 3 variants → correct sale lines.
3. All resulting lines share one `mix_batch_id`.
4. Quantity rule enforced inside the sale flow.
5. Edit mix (update + add + zero) without duplicates.
6. Multi-company: reject a mix from another company.
7. Price comes from the standard pricelist.

Phase 3:
1. Mix Sale Order → Confirm → delivery inherits correct moves (count, product,
   quantities) without any extra configurator.
2. Same `mix_batch_id` flows from sale lines to delivery moves.
3. Internal transfer: Add Mix on a 5-attribute product → 3 variants → 3 moves.
4. Availability is computed from the transfer `location_id`; over-requesting is
   allowed (no blocking).
5. Edit Mix on a non-done transfer (update/add/remove) without duplicate moves.
6. Done transfer: any mix edit is blocked (read-only).
7. Multi-company: a mix from another company is rejected.
8. Regression: `mix_enabled=False` → standard picking behaviour, no mix move.

Phase 4:
1. Mix Sale Order → Create Invoice → correct invoice lines (count, product,
   quantities) per the invoice policy, without any extra configurator.
2. Same `mix_batch_id` flows from sale lines to invoice lines.
3. Direct invoice: Add Mix on a 5-attribute product → 3 variants → correct
   invoice lines.
4. Direct invoice creates **no** `stock.move`.
5. Price/tax on each invoice line come from the standard mechanism (not a
   hardcoded value).
6. Edit Mix on a draft invoice (update/add/remove) without duplicate lines.
7. Posted invoice: any mix edit is blocked.
8. Multi-company: a mix from another company is rejected.
9. Regression: `mix_enabled=False` → standard invoice behaviour (sale and direct).

Phase 5:
1. Full return of a mix delivery → the reverse moves keep the same `mix_batch_id`.
2. Partial return (one variant) → traceability is correct on the returned variant only.
3. Normal delivery (`mix_enabled=False`) → return works 100% standard, no errors.
4. Returns smart button shows the correct return picking.
5. Regression: the return wizard exposes no extra fields and behaves standard.

Phase 6:
1. Matrix metadata: attributes come back in template order with their values;
   every variant is enriched with `attribute_values`, `default_code`, `barcode`.
2. Filtering is order-independent (same result for any order of the same filter ids).
3. An impossible filter combination returns no variants.
4. No filter returns all variants.
5. The `quantity_rule` payload reflects the template thresholds.
6. Regression: `get_mix_variants_data` keeps its plain-list shape (additive keys only).

Run:

```bash
docker exec odoo_clean_web odoo --db_host=db --db_user=odoo --db_password=odoo \
  --http-port=0 -u flousflow_product_mix_pack -d test --test-enable --stop-after-init
```

Result (verified): `0 failed, 0 error(s) of 47 tests`.

## Known limitations / next phases

- No `i18n/ar.po` yet (not required by this phase's scope; the module logs an
  informational "no translation for language ar_001" line — harmless).
- `state` is defined but only `draft → confirmed` is wired; `done` and
  cancellation come later.
- The matrix is a stable grid: a filtered-out combination is rendered disabled
  (not hidden), by design (see Phase 6 Technical Notes §4).
- **Mix Presets** (Standard Box, Large Sizes, …) are intentionally out of scope
  and would be an optional Phase 7.
