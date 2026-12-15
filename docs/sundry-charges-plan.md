# Sundry Charges order type: build plan

## Goal

A fourth order type, **Sundry Charges**, for work that is not a Goods In,
Goods Out or Transport job, such as waste disposal and labour.

Requirements agreed with SAE:

- Charges happen several times a week and are billed at month end.
- They go on the customer's **warehouse** invoice.
- A charge can stand alone (a Sundry Charges order) or be an extra line on
  an existing job.
- Clients do not see Sundry Charges orders in MySAE.

Not in scope: stock, pickings, transport legs, carrier booking, customs, new
reports.

## Design

- A Sundry Charges order holds only service products. It has no picking and no
  legs.
- **Finished rule:** a confirmed Sundry Charges order counts as finished. Its
  billing date is the order date, so staff set the order date to the day of the
  work. Batch Invoice picks it up in that month's run.
- **Invoice family:** a new product field, *Invoice As* (Automatic / Warehouse /
  Transport), is copied to `sale.order.line.invoice_service_type` when a line is
  created, unless that field is already set. Sundry products are set to
  Warehouse. A sundry line added to a Transport job therefore still goes on the
  warehouse invoice and gets warehouse VAT. Lines on Sundry Charges orders fall
  to warehouse without this field.

## Changes by module

### sale_goods_order (bump to 18.0.1.24.0)

1. `models/sale_order.py`
   - Add `('sundry', 'Sundry Charges')` to `ORDER_TYPE`.
   - Add `'sundry': 'sale.order.sundry'` to `_set_order_type_sequence_names`.
   - Extend `_check_transport_order_has_no_stock_moves` to Sundry Charges
     (services only).
   - Add `sundry` to the cost-centre `ref` rule (`_prepare_invoice`).
   - Add the *Invoice As* default on `sale.order.line` create
     (`_add_product_taxes_to_vals` runs after it, so tax follows).
2. `models/product_template.py` (or the existing product inherit): add the
   *Invoice As* field and show it on the product form.
3. `data/order_sequence_data.xml`: add sequence `sale.order.sundry`, prefix `SC`.
4. New data record (noupdate): the "Sundry Charges" `sale.order.template` with
   `order_type = sundry`.
5. `models/account_move.py`: no change. The warehouse invoice PDF picks its
   lines by `invoice_service_type`, so sundry lines print on it already.
6. `views/sale_order_views.xml`
   - Sundry Charges form: hide the goods and transport fields (warehouse
     addresses, legs, packages, containers, customs).
   - Search: add a "Sundry Charges" type filter. Add a sundry branch to
     **To Invoice** (confirmed and to invoice). Keep sundry orders out of
     **In Progress**.
7. `views/menu.xml`: add a "Sundry Charges" action and menu next to the
   Goods and Transport menus.

### sae_batch_invoice (bump)

- `_get_order_types`: add `sundry` to the goods (warehouse) family and to "all".
- `_get_order_billing_date`: Sundry Charges returns `(date_order, False, False)`.
- `_get_line_family`: a line with `invoice_service_type = warehouse` is
  warehouse first, even on a Transport order (otherwise transport orders send
  every line to the transport invoice). No such lines existed on staging. Grouping by partner, family and cost centre then
  merges them into the customer's warehouse invoice.

### mysae_integration (bump)

- Add a read `ir.rule` for `group_mysae_service` on `sale.order` with domain
  `['|', ('sale_order_template_id', '=', False), ('sale_order_template_id.order_type', '!=', 'sundry')]`
  and the same through `order_id` on `sale.order.line`. The `= False` branch
  keeps orders without a template visible.
- Check that the MySAE portal still loads order lists and invoices with the
  rule active.

### sae_client_reports

No code change expected. The job type label comes from the selection, and the
lines land in Handling through `invoice_service_type`. Confirm with a test.

## Setup on staging (UI, not code)

Service products, all with *Invoice As* = Warehouse and standard VAT:

| Product | Unit | Price |
|---|---|---|
| General Waste Disposal | m³ | £55.00 |
| Wee Waste Disposal | kg | £2.50 |
| Waste Collection Fee | Units | £75.00 |
| Clinical Waste Disposal | Units | entered on each order |
| Labour | Hours | rate to confirm |

## Tests

- `sale_goods_order`:
  - a Sundry Charges order gets an `SC` number;
  - a storable product is refused;
  - *Invoice As* sets `invoice_service_type` and tax;
  - the warehouse invoice rows include sundry lines.
- `sae_batch_invoice`:
  - a confirmed Sundry Charges order is billed in the period of its order
    date, on the customer's warehouse invoice, merged with goods lines;
  - a sundry line on a Transport job lands on the warehouse invoice.
- `mysae_integration`: the service user cannot read a Sundry Charges order.

## Deploy

Upgrade `sale_goods_order`, `sae_batch_invoice` and `mysae_integration`. Then
create the products on staging.

## Open points for SAE

1. The labour hourly rate, or whether it varies.
2. Whether VAT is standard rate on all waste and labour charges.
3. Whether staff are happy to set the order date to the day of the work, since
   that date decides the billing month.
