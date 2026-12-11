# CLAUDE.md

Guidance for Claude Code in this repo. Read alongside `AGENTS.md` (carrier
adapter hints) and `README.md` (module table, branch rules).

@AGENTS.md

## Response style

Work in Caveman Lite mode by default: short, concise answers with no fluff.
Give a full explanation only when one is asked for.

## What this is

Monorepo of SAE Logistics custom and vendored **Odoo 18** addons. One plain
directory per addon at the repo root; the checkout is added to Odoo's
`addons_path`. No build step, no submodules, no other repos (old ones archived).

There is no production instance. Staging (Cloudpepper) is the only deployed
Odoo. Changes reach it via PR → merge → pull on server → restart/upgrade.

## Module map

Dependency order, lowest first:

| Module | Role |
|---|---|
| `partner_cost_centre` | Cost centres on partners, used on invoices and reports |
| `partner_identification`, `partner_identification_eori`, `product_harmonized_system` | Vendored OCA (no upstream history) |
| `ms_hide_chatter`, `ps_partner_address_autofill` | Vendored third-party |
| `sale_goods_order` | **Core business module.** Goods In / Goods Out / Transport orders, `sale.transport.leg`, packaging (`sale.package.line`), containers, materials, invoicing logic, printouts |
| `transport_booking_core` | Carrier-agnostic per-leg booking: `booking_state`, adapter registry (`booking/adapter.py`), labels, collection label email |
| `apc_uk_shipping`, `dpd_local_uk_shipping` | Carrier adapters. DPD also owns `dpd.webhook.event` |
| `transport_label_qz` | Thermal label printing via QZ Tray |
| `sae_batch_invoice` | Batch invoicing wizard with preview; splits warehouse vs transport invoices |
| `sae_commercial_invoice` | Customs commercial invoice (PDF + XLSX from one data builder) |
| `sae_driver_manifest` | Driver manifest / GRN report |
| `sae_client_reports` | Monthly client cost reports, portal access |
| `mysae_integration` | Least-privilege group, record rules and `mysae.service` methods for the MySAE portal integration user; portal access groups |
| `sae_warehouse_menu` | Warehouse-staff app (menus/actions only) |
| `sae_uk_tariff` | HMRC UK tariff sync into `hs.code` |
| `sae_mail` | Outbound email guard on `ir.mail_server`; params `sae_mail.mode`, `sae_mail.allowlist`, `sae_mail.redirect_to` |

Largest files: `sale_goods_order/models/transport_leg.py`,
`sale_goods_order/models/sale_order.py`,
`sale_goods_order/models/account_move.py`.

## Domain model essentials

- `sale.order.order_type` (`goods_in` / `goods_out` / `transport`) is a
  **related field from `sale_order_template_id`**, not set directly. Order
  name sequences are chosen per type.
- `sale.transport.leg` (defined in `sale_goods_order`) has an operational
  `state` (`scheduled` → `in_transit` → `completed`). `transport_booking_core`
  adds `booking_state` (`none` / `pending` / `booked` / `failed`).
- Transport orders have no pickings. Goods orders do; legs on them must not
  be booked, dispatched or moved to In Transit/Completed until the linked
  `stock.picking` is validated.
- Leg pickup/drop contact fields are being converted to readonly `related`
  mirrors of the location partner. Do not add new editable copies.
- VAT on transport follows the job's legs, not the customer: any leg starting
  or ending outside the UK makes the whole job 0%. See `docs/decisions.md`.

## Carrier adapters

Contract lives in `transport_booking_core/booking/adapter.py`:

- Subclass `TransportBookingAdapter`, set `provider_code`, decorate with
  `@register_adapter`.
- `book(leg)` returns `BookingResult` or raises `TransportBookingError`.
- Adapters are stateless and **must never write leg fields**. The core
  writes tracking code, booking ref, label and failure message.
- Set `supports_remote_cancel = True` only when `cancel()` really voids the
  booking at the carrier.

Full guide: `docs/NEW_CARRIER_ADAPTER_HANDOFF.md`. Carrier API notes live in
`apc_kb/` and `dpd_api_kb/` (git-ignored, local only).

## Conventions

- New SAE modules: technical name `sae_*`; manifest `name` starts with `SAE `.
- Version format `18.0.x.y.z`. Bump the manifest version on any data/schema
  change. Put upgrade scripts in `<module>/migrations/<version>/post-migrate.py`.
- Odoo stores dimensions in mm; APC and DPD want cm.
- Avoid features built for one or two clients. Prefer a generic option.
- Customer-facing text (emails, PDFs) must not mention Odoo.
- Docs written for SAE describe logic only. No staging order or invoice
  numbers.
- `sale_goods_order/account_move.py` at the module root is a dead leftover
  from the repo merge. The live code is `sale_goods_order/models/account_move.py`.

## Workflow

- `main` is protected. Branch (`feat/…`, `fix/…`, `chore/…`), push, open a PR.
  One approval required; no direct pushes or force-pushes.
- Deploy: Python-only change → restart Odoo. View/XML/data/field change →
  upgrade the module (`-u <module>` or Apps → Upgrade).
- The `odoo` MCP server in `.mcp.json` points at staging. Writes go through
  `validate_write` → `execute_approved_write` and need the user's approval.

## Tests

Tests live in `<module>/tests/` (Odoo `TransactionCase`). No CI. Run them in a
throwaway Odoo 18 container, not against staging:

```bash
# postgres:16 on a docker network, then odoo:18 with --entrypoint bash:
pip install --target /tmp/py odoo-test-helper   # needed by partner_identification tests
PYTHONPATH=/tmp/py odoo --db_host=<pg-host> -d test_<mod> \
  -i <mod> --test-enable --test-tags=/<mod> --stop-after-init
```

Pass `--db_host` with `--entrypoint bash`; the image's default entrypoint
forces host `db`. The dev machine is short on disk: ask before pulling
images, and remove them afterwards.

## Other files

- `docs/` — decisions log (`decisions.md`), handover notes, plans.
- `tools/clean_test_data.py` — raw-SQL test-data purge for a copied DB.
  Dry run by default; needs `CLEANUP_COMMIT=1` and `CLEANUP_DB=<name>` to
  commit. Run via `odoo-bin shell`. Destructive: never run against staging
  without explicit instruction.
