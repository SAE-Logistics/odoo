# -*- coding: utf-8 -*-
"""Delete one customer's test orders, leaving their stock as it is.

For a customer whose old test orders should disappear (for example before
giving them portal access) while their on-hand stock numbers stay as they are.

What it does, for every sale order of the customer (and its contacts):
1. Deletes the draft customer invoices / credit notes of the customer.
   Stops if any is posted: posted invoices need a credit note, not a delete.
2. Clears booking_state on booked legs. Old test bookings have nothing
   left to void at the carrier, and a booked leg blocks the cancel and delete.
3. Cancels the confirmed orders. Pickings that are not done are cancelled
   (only reservations are released); done pickings are never touched.
4. Deletes the transport legs, the pickings that are not done, then the orders.
5. Compares every stock.quant quantity with a snapshot taken before step 1.
   If anything changed, it rolls everything back.

Done pickings stay as stock history, no longer linked to an order. Their
stock moves are what hold the on-hand quantities.

SAFETY
- Dry run by default: does everything, prints the result, then ROLLS BACK.
- To commit, set CLEANUP_COMMIT=1 and CLEANUP_DB=<exact database name>.

RUN (on the server):
    echo "exec(open('tools/clean_partner_orders.py').read())" | \\
        CLEANUP_PARTNER_ID=<id> \\
        odoo-bin shell -c <odoo.conf> -d <db> --no-http

    echo "exec(open('tools/clean_partner_orders.py').read())" | \\
        CLEANUP_PARTNER_ID=<id> CLEANUP_COMMIT=1 CLEANUP_DB=<db> \\
        odoo-bin shell -c <odoo.conf> -d <db> --no-http

When running as another user via sudo, pass the variables through env,
because sudo drops them: ``sudo -u odoo env CLEANUP_PARTNER_ID=<id> ...``.
"""
import os

PARTNER_ID = int(os.environ.get("CLEANUP_PARTNER_ID") or 0)
COMMIT = os.environ.get("CLEANUP_COMMIT") == "1"
EXPECTED_DB = os.environ.get("CLEANUP_DB")

cr = env.cr  # noqa: F821  (``env`` is provided by odoo-bin shell)


def _stop(msg):
    cr.rollback()
    raise SystemExit("STOPPED, nothing changed: %s" % msg)


if not PARTNER_ID:
    _stop("set CLEANUP_PARTNER_ID=<res.partner id>")
if COMMIT and EXPECTED_DB != cr.dbname:
    _stop("CLEANUP_DB=%r does not match database %r" % (EXPECTED_DB, cr.dbname))

partner = env["res.partner"].browse(PARTNER_ID).exists()  # noqa: F821
if not partner:
    _stop("partner %s not found" % PARTNER_ID)

print("%s on database %s, customer %s (%s)" % (
    "COMMIT" if COMMIT else "DRY RUN", cr.dbname, partner.display_name, partner.id))


def _quant_snapshot():
    env["stock.quant"].flush_model(["quantity"])  # noqa: F821
    cr.execute("SELECT id, quantity FROM stock_quant")
    return dict(cr.fetchall())


before = _quant_snapshot()

orders = env["sale.order"].search([("partner_id", "child_of", partner.id)])  # noqa: F821
print("\nOrders: %d (%s)" % (len(orders), ", ".join(
    "%s=%d" % (s, len(orders.filtered(lambda o, s=s: o.state == s)))
    for s in sorted(set(orders.mapped("state"))))))

# 1. Draft invoices -----------------------------------------------------------
moves = env["account.move"].search([  # noqa: F821
    ("partner_id", "child_of", partner.id),
    ("move_type", "in", ("out_invoice", "out_refund")),
]) | orders.invoice_ids
posted = moves.filtered(lambda m: m.state != "draft")
if posted:
    _stop("posted/cancelled invoices exist: %s" % ", ".join(posted.mapped("name")))
print("Draft invoices deleted: %d" % len(moves))
moves.unlink()

# 2. Booked legs --------------------------------------------------------------
legs = orders.transport_all_leg_ids | env["sale.transport.leg"].search(  # noqa: F821
    [("order_id", "in", orders.ids)])
booked = legs.filtered(lambda leg: leg.booking_state == "booked")
print("Booked legs cleared: %d (%s)" % (len(booked), ", ".join(booked.mapped("display_name"))))
booked.write({"booking_state": "none"})

# 3. Cancel -------------------------------------------------------------------
to_cancel = orders.filtered(lambda o: o.state not in ("draft", "cancel"))
print("Orders cancelled: %d" % len(to_cancel))
to_cancel.with_context(disable_cancel_warning=True).action_cancel()

# 4. Delete -------------------------------------------------------------------
pickings = orders.picking_ids
done = pickings.filtered(lambda p: p.state == "done")
other = pickings - done
print("Transport legs deleted: %d" % len(legs))
legs.unlink()
print("Pickings deleted (not done): %d" % len(other))
other.unlink()
print("Pickings kept (done, stock history): %d (%s)" % (
    len(done), ", ".join(done.mapped("name"))))
print("Orders deleted: %d" % len(orders))
orders.unlink()

# 5. Stock check --------------------------------------------------------------
after = _quant_snapshot()
changed = {
    qid for qid in set(before) | set(after)
    if round(before.get(qid, 0.0), 6) != round(after.get(qid, 0.0), 6)
}
if changed:
    _stop("stock.quant quantities changed for quants %s" % sorted(changed))
print("\nStock check: all %d quant quantities unchanged." % len(after))

if COMMIT:
    cr.commit()
    print("COMMITTED.")
else:
    cr.rollback()
    print("DRY RUN finished: all changes ROLLED BACK. Nothing was changed.")
