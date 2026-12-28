# -*- coding: utf-8 -*-
"""Remove test transactions from a COPY of staging so it can become production.

Keeps configuration and master data: companies, users, partners, products,
prices, taxes, fiscal positions, carriers, services, package types, layouts.

Deletes all transactional data: sale/transport orders and legs, carrier
options, pickings and stock moves, quants (stock goes to zero), lots,
packages, invoices, bills, payments, journal entries, DPD webhook events,
client reports, plus the chatter, activities and attachments of those records.
Optionally purchase orders, CRM leads and project tasks (flags below).
Then resets order / picking sequences so numbering starts again.

Also removes what must not reach production:
- Odoo demo records. Found by XML ID in the demo files of the installed
  modules, never by module name, because the same modules own real setup.
- Our own test client(s) and test portal logins (TEST_CLIENTS below).
- Odoo's demo companies (archived, with their warehouses).
- Queued email, SMS and letters.
A demo or test record that a real record still uses is NOT deleted. It is
archived when possible and listed under "KEPT", so it can be fixed by hand.
Demo loading is switched off, otherwise the next module upgrade would put the
deleted demo records back.

SAFETY
- Default is a DRY RUN: everything is executed inside one transaction, the
  before/after counts are printed, then the transaction is ROLLED BACK.
  A dry run therefore also proves the deletes go through (FK errors etc.).
- To commit, set CLEANUP_COMMIT=1 and CLEANUP_DB=<exact database name>.
- Refuses to run if any APC/DPD carrier is already on a live environment
  (live bookings may exist) unless CLEANUP_ALLOW_LIVE=1.
- Raw SQL is used on purpose: Odoo's ORM blocks deleting posted invoices,
  done stock moves and booked legs, and the custom unlink() hooks would try
  to recompute orders that are being deleted anyway. Bypasses lock dates
  and the hash chain, so ONLY run it on the copy, never on a database that
  holds real data.

RUN (on the server, against the copied database, Odoo stopped or idle):
    echo "exec(open('tools/clean_test_data.py').read())" | \
        odoo-bin shell -c <odoo.conf> -d <prod_db> --no-http

    echo "exec(open('tools/clean_test_data.py').read())" | \
        CLEANUP_COMMIT=1 CLEANUP_DB=<prod_db> \
        odoo-bin shell -c <odoo.conf> -d <prod_db> --no-http

Take a database backup before the committing run.
"""

import csv
import io
import os
import re
from collections import Counter

from lxml import etree

from odoo.modules.module import get_manifest
from odoo.tools.misc import file_open

# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------
CLEAR_PURCHASE = True    # purchase orders (assumed test-only on staging)
CLEAR_CRM = True         # every lead on staging is an Odoo demo lead (checked 2026-12-28)
CLEAR_PROJECT = False    # project tasks: may be real internal tasks

# Test customers to ARCHIVE (not delete), e.g. [2148, 2143]. Fill in after
# SAE confirms the list. Duplicate customers are merged in the UI instead
# (Contacts > select both > Action > Merge).
TEST_PARTNER_IDS = []

# Test clients removed with their contacts, users, products and warehouse.
# Looked up by exact name / code; the script stops if one matches twice.
TEST_CLIENTS = [
    {"partner": "Baker Street Ltd", "warehouse_code": "221B", "category": "Baker Street"},
]

# Portal logins treated as tests: "+" aliases and reserved example domains.
# Internal users are never matched. Check the printed list before committing.
TEST_LOGIN_RE = r"(\+[^@]*@|@example\.com$|\.example$)"
KEEP_LOGINS = set()

# Demo records to keep, as "module.xml_id" (for example one SAE has reused).
KEEP_XMLIDS = set()

COMMIT = os.environ.get("CLEANUP_COMMIT") == "1"
EXPECTED_DB = os.environ.get("CLEANUP_DB")
ALLOW_LIVE = os.environ.get("CLEANUP_ALLOW_LIVE") == "1"

cr = env.cr  # noqa: F821  (``env`` is provided by odoo-bin shell)


def _model_table(model):
    if model not in env:  # noqa: F821
        return None
    m = env[model]  # noqa: F821
    if m._abstract or m._transient or not m._auto:
        return None
    return m._table


def _table_exists(table):
    cr.execute("SELECT to_regclass(%s)", (table,))
    return cr.fetchone()[0] is not None


def _count(table, where="TRUE"):
    cr.execute('SELECT count(*) FROM "%s" WHERE %s' % (table, where))
    return cr.fetchone()[0]


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------
if COMMIT and EXPECTED_DB != cr.dbname:
    raise SystemExit(
        "Refusing to commit: CLEANUP_DB=%r does not match database %r."
        % (EXPECTED_DB, cr.dbname))

live = env["delivery.carrier"].with_context(active_test=False).search([  # noqa: F821
    "|",
    "&", ("delivery_type", "=", "apc"), ("apc_environment", "=", "live"),
    "&", ("delivery_type", "=", "dpd_local"), ("dpd_local_environment", "=", "live"),
])
if live and not ALLOW_LIVE:
    raise SystemExit(
        "Refusing to run: carriers already on LIVE (%s). Live bookings may "
        "exist in this database. Set CLEANUP_ALLOW_LIVE=1 only if you are "
        "sure there are none." % ", ".join(live.mapped("name")))

print("=" * 72)
print("Database: %s   Mode: %s" % (cr.dbname, "COMMIT" if COMMIT else "DRY RUN (rollback)"))
print("=" * 72)

# Journal entries by journal type/state, so nothing unexpected is wiped.
cr.execute("""
    SELECT j.type, m.move_type, m.state, count(*)
      FROM account_move m JOIN account_journal j ON j.id = m.journal_id
     GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
""")
print("\nJournal entries to delete (journal type / move type / state / count):")
for row in cr.fetchall():
    print("  %-10s %-12s %-8s %6d" % row)

# ---------------------------------------------------------------------------
# Delete plan: (model, extra WHERE) in dependency order. Children first.
# ---------------------------------------------------------------------------
PLAN = [
    # Online payments linked to orders/invoices
    ("payment.transaction", None),
    # Accounting
    ("account.partial.reconcile", None),
    ("account.full.reconcile", None),
    ("account.analytic.line", "move_line_id IS NOT NULL"),
    ("account.payment", None),
    ("account.bank.statement.line", None),
    ("account.bank.statement", None),
    # Stock valuation / landed costs reference both moves and entries
    ("stock.valuation.adjustment.lines", None),
    ("stock.landed.cost", None),
    ("stock.valuation.layer", None),
    ("account.move.line", None),
    ("account.move", None),
    # Transport legs and carrier data
    ("dpd.webhook.event", None),
    ("sale.carrier.service.option.surcharge.line", None),
    ("sale.carrier.service.option", None),
    ("sale.transport.leg.surcharge.line", None),
    ("sale.transport.leg", None),
    ("transport.product.line", None),
    # Stock
    ("stock.scrap", None),
    ("stock.move.line", None),
    ("stock.move", None),
    ("stock.quant", None),
    ("stock.picking.consumption.line", None),
    ("stock.picking.container", None),
    ("sale.package.line", None),
    ("stock.picking", None),
    ("stock.picking.batch", None),
    ("stock.quant.package", None),
    ("stock.lot", None),
    # Sales
    ("sale.order.option", None),
    ("sale.order.line", None),
    ("sale.order", None),
    ("procurement.group", None),
    # Generated client reports
    ("sae.client.report", None),
]
if CLEAR_PURCHASE:
    PLAN += [("purchase.order.line", None), ("purchase.order", None)]
if CLEAR_CRM:
    PLAN += [("crm.lead", None)]
if CLEAR_PROJECT:
    PLAN += [("project.task", None)]
# Nothing queued on staging may go out from production.
PLAN += [("mail.mail", None), ("mail.scheduled.message", None),
         ("sms.sms", None), ("snailmail.letter", None)]

cleared_models = []  # models where every row was removed -> clear chatter too
results = []
for model, where in PLAN:
    table = _model_table(model)
    if not table or not _table_exists(table):
        results.append((model, "-", "-", "not installed"))
        continue
    where_sql = where or "TRUE"
    before = _count(table)
    cr.execute('DELETE FROM "%s" WHERE %s' % (table, where_sql))
    after = _count(table)
    results.append((model, before, after, ""))
    if where is None:
        cleared_models.append(model)

# Chatter, activities, followers and attachments of the cleared records.
for model in cleared_models:
    cr.execute("DELETE FROM mail_message WHERE model = %s", (model,))
    cr.execute("DELETE FROM mail_activity WHERE res_model = %s", (model,))
    cr.execute("DELETE FROM mail_followers WHERE res_model = %s", (model,))
    # Files on disk are removed later by Odoo's filestore garbage collector.
    cr.execute("DELETE FROM ir_attachment WHERE res_model = %s", (model,))

print("\n%-45s %8s %8s" % ("Model", "Before", "After"))
for model, before, after, note in results:
    print("%-45s %8s %8s  %s" % (model, before, after, note))

env.invalidate_all()  # noqa: F821  (ORM cache still holds deleted rows)

# ---------------------------------------------------------------------------
# Demo companies: archived. Deleting a company with a chart of accounts is not
# worth the risk, and an archived one is out of every menu and report.
# ---------------------------------------------------------------------------
main_company = env.ref("base.main_company")  # noqa: F821
print("\nDemo companies archived:")
for xmlid in ("stock.res_company_1", "base.demo_company_uk"):
    company = env.ref(xmlid, raise_if_not_found=False)  # noqa: F821
    if not company or company == main_company:
        continue
    users = env["res.users"].with_context(active_test=False).search(  # noqa: F821
        [("company_ids", "in", company.ids)])
    for user in users:
        vals = {"company_ids": [(3, company.id)]}
        if user.company_id == company:
            vals = {"company_id": main_company.id,
                    "company_ids": [(4, main_company.id), (3, company.id)]}
        user.write(vals)
    env["stock.warehouse"].search([("company_id", "=", company.id)]).write({"active": False})  # noqa: F821
    company.write({"active": False})
    print("  %s (removed from %d users)" % (company.name, len(users)))

# ---------------------------------------------------------------------------
# Demo and test master data: collect the targets
# ---------------------------------------------------------------------------
# Handled models, in delete order. Demo records of any other model are only
# counted in the output.
TARGET_MODELS = [
    "calendar.event", "product.supplierinfo", "stock.warehouse.orderpoint",
    "stock.putaway.rule", "fleet.vehicle.odometer", "fleet.vehicle.log.services",
    "fleet.vehicle.log.contract", "fleet.vehicle", "product.document",
    "product.combo.item", "product.combo", "product.product",
    "product.template", "product.attribute", "product.category",
    "stock.location", "stock.storage.category", "stock.warehouse",
    "res.users", "res.partner.bank", "hr.employee", "res.partner",
    "res.partner.category",
]
ARCHIVE_ONLY = {"stock.warehouse"}  # archives its locations, routes and types


def _all(model):
    return env[model].sudo().with_context(active_test=False)  # noqa: F821


def _file_xmlids(module, filenames):
    """XML IDs declared in a module's data files, as "module.name"."""
    found = set()
    for filename in filenames:
        ext = os.path.splitext(filename)[1].lower()
        if ext not in (".xml", ".csv"):
            continue
        with file_open("%s/%s" % (module, filename), "rb") as handle:
            content = handle.read()
        if ext == ".xml":
            root = etree.fromstring(content)
            names = [n.get("id") for n in root.iter("record", "template", "menuitem")]
        else:
            names = [r.get("id") for r in csv.DictReader(io.StringIO(content.decode("utf-8-sig")))]
        found.update(n if "." in n else "%s.%s" % (module, n) for n in names if n)
    return found


demo_xmlids, real_xmlids = set(), set()
for module in env["ir.module.module"].search([("state", "=", "installed")]).mapped("name"):  # noqa: F821
    manifest = get_manifest(module)
    if not manifest:
        print("WARNING: no source for installed module %s, demo files not read" % module)
        continue
    demo_xmlids |= _file_xmlids(module, manifest.get("demo") or [])
    real_xmlids |= _file_xmlids(module, manifest.get("data") or [])
# Demo files also adjust real records (main company, admin): never touch those.
demo_xmlids -= real_xmlids | KEEP_XMLIDS

targets = {model: set() for model in TARGET_MODELS if model in env}  # noqa: F821
other_demo = Counter()
for data in env["ir.model.data"].sudo().search([]):  # noqa: F821
    # The chart of accounts creates its demo from Python: account.1_demo_bank_1
    is_demo = data.complete_name in demo_xmlids or (
        data.module == "account" and re.match(r"\d+_demo_", data.name)
        and data.complete_name not in KEEP_XMLIDS)
    if not is_demo:
        continue
    if data.model in targets:
        targets[data.model].add(data.res_id)
    elif data.model in env and _all(data.model).browse(data.res_id).exists():  # noqa: F821
        other_demo[data.model] += 1

for client in TEST_CLIENTS:
    partner = _all("res.partner").search([("name", "=", client["partner"]), ("parent_id", "=", False)])
    warehouse = _all("stock.warehouse").search([("code", "=", client["warehouse_code"])])
    category = _all("product.category").search([("name", "=", client["category"]), ("parent_id", "=", False)])
    for found in (partner, warehouse, category):
        if len(found) > 1:
            raise SystemExit("Test client %s matches several %s records: %s"
                             % (client["partner"], found._name, found.ids))
    if partner:
        contacts = _all("res.partner").search([("id", "child_of", partner.ids)])
        targets["res.partner"].update(contacts.ids)
        targets["res.users"].update(_all("res.users").search(
            [("partner_id", "in", contacts.ids), ("share", "=", True)]).ids)
    targets["stock.warehouse"].update(warehouse.ids)
    if category:
        categories = _all("product.category").search([("id", "child_of", category.ids)])
        targets["product.category"].update(categories.ids)
        targets["product.template"].update(
            _all("product.template").search([("categ_id", "in", categories.ids)]).ids)

targets["res.users"].update(
    u.id for u in _all("res.users").search([("share", "=", True)])
    if re.search(TEST_LOGIN_RE, u.login or "") and u.login not in KEEP_LOGINS)

# Records that belong together: variants, combo choices, a user's contact.
targets["product.template"].update(
    _all("product.product").browse(targets["product.product"]).exists().product_tmpl_id.ids)
targets["product.product"].update(
    _all("product.product").search([("product_tmpl_id", "in", list(targets["product.template"]))]).ids)
if "product.combo.item" in targets:
    targets["product.combo.item"].update(
        _all("product.combo.item").search([("combo_id", "in", list(targets["product.combo"]))]).ids)
targets["res.partner"].update(
    _all("res.users").browse(targets["res.users"]).exists().partner_id
    .filtered(lambda p: not p.is_company).ids)

# Hard stops, whatever the lists above say.
system_users = env["res.users"]  # noqa: F821
for xmlid in ("base.user_root", "base.user_admin", "base.public_user",
              "base.default_user", "base.template_portal_user_id"):
    system_users |= env.ref(xmlid, raise_if_not_found=False) or env["res.users"]  # noqa: F821
internal_users = _all("res.users").search([("share", "=", False)]) - _all("res.users").browse(targets["res.users"])
protected_users = system_users | internal_users
targets["res.users"] -= set(protected_users.ids)
targets["res.partner"] -= set((protected_users.partner_id | main_company.partner_id).ids)
for model in targets:
    targets[model] = set(_all(model).browse(targets[model]).exists().ids)

# Odoo's demo bank account sits on SAE's own Bank journal: unlink it there.
journals = _all("account.journal").search(
    [("bank_account_id", "in", list(targets["res.partner.bank"])), ("company_id", "=", main_company.id)])
for journal in journals:
    print("\nDemo bank account %s removed from journal %s"
          % (journal.bank_account_id.acc_number, journal.name))
journals.write({"bank_account_id": False})

# ---------------------------------------------------------------------------
# Which targets does a real record still use?
# ---------------------------------------------------------------------------
# Logs and housekeeping do not count as use.
IGNORED_PREFIXES = ("mail.", "discuss.", "bus.", "ir.", "gamification.",
                    "website.", "digest.", "calendar.", "res.users.")
# Labels: a many2many link from a real record counts as use.
LABEL_MODELS = {"res.partner.category"}


def _references(model):
    """(model, field) pairs whose value blocks deleting a record of ``model``."""
    refs = []
    for name, cls in env.registry.items():  # noqa: F821
        if cls._abstract or cls._transient or not cls._auto or name.startswith(IGNORED_PREFIXES):
            continue
        for field in cls._fields.values():
            if not field.store or field.comodel_name != model or field.name in ("create_uid", "write_uid"):
                continue
            if field.type == "many2one":
                # Cascade means owned by the record. A cascading parent link
                # is different: it would take real children with it.
                if field.ondelete == "cascade" and name != model:
                    continue
            elif not (field.type == "many2many" and model in LABEL_MODELS):
                continue
            refs.append((name, field.name))
    return refs


references = {model: _references(model) for model in targets}
kept = {}  # (model, id) -> reason
changed = True
while changed:  # a kept record keeps what it uses
    changed = False
    for model, ids in targets.items():
        free = [i for i in ids if (model, i) not in kept]
        if not free:
            continue
        for ref_model, ref_field in references[model]:
            for user in _all(ref_model).search([(ref_field, "in", free)]):
                if user.id in targets.get(ref_model, ()) and (ref_model, user.id) not in kept:
                    continue
                for record in user[ref_field]:
                    if record.id in ids and (model, record.id) not in kept:
                        kept[(model, record.id)] = "used by %s %s (%s)" % (
                            ref_model, user.id, ref_field)
                        changed = True


# ---------------------------------------------------------------------------
# Delete, else archive. Every record is printed.
# ---------------------------------------------------------------------------
def _describe(record):
    label = "%s %s: %s" % (record._name, record.id, record.display_name)
    if record._name == "res.users":
        label += " <%s>" % record.login
    if record.write_uid.id not in (False, 1):
        label += "   [last edited by %s, %s]" % (record.write_uid.name, record.write_date.date())
    return label


print("\nDemo and test records")
not_removed = []
for model in TARGET_MODELS:
    if model not in targets:
        continue
    for record in _all(model).browse(sorted(targets[model])):
        if not record.exists():
            continue  # went with its parent
        label = _describe(record)
        reason = kept.get((model, record.id))
        if model in ARCHIVE_ONLY:
            reason = "archive only"
        if not reason:
            try:
                with cr.savepoint():
                    record.unlink()
                print("  DELETED   %s" % label)
                continue
            except Exception as error:  # any refusal means archive instead
                env.invalidate_all()  # noqa: F821
                reason = str(error).strip().splitlines()[0]
        action = "KEPT     "
        if "active" in record._fields:
            try:
                with cr.savepoint():
                    record.write({"active": False})
                action = "ARCHIVED "
            except Exception as error:
                env.invalidate_all()  # noqa: F821
                reason += "; cannot archive: %s" % str(error).strip().splitlines()[0]
        not_removed.append("  %s %s   <- %s" % (action, label, reason))
print("\nNot deleted (archived or KEPT), check each one:")
print("\n".join(not_removed) or "  none")
print("\nDemo records of other models, left in place: %s"
      % (", ".join("%s %d" % item for item in sorted(other_demo.items())) or "none"))

# Without this, the next upgrade of these modules reloads their demo files.
cr.execute("UPDATE ir_module_module SET demo = false WHERE demo")
print("\nDemo loading switched off for %d modules" % cr.rowcount)
env.invalidate_all()  # noqa: F821

# ---------------------------------------------------------------------------
# Sequences: order numbers and picking numbers restart at 1.
# Invoice numbers need no reset: Odoo 18 numbers each journal from the last
# entry, so with no entries left the next invoice is .../00001. To start at
# another number, type it on the first invoice before posting it.
# ---------------------------------------------------------------------------
Seq = env["ir.sequence"].sudo()  # noqa: F821
codes = ["sale.order", "sale.order.goods.in", "sale.order.goods.out",
         "sale.order.transport", "sale.order.sundry", "purchase.order",
         "picking.batch", "picking.wave", "account.payment", "stock.scrap",
         "stock.lot.serial", "procurement.group", "stock.quant.package",
         "stock.landed.cost"]
seqs = Seq.search([("code", "in", codes)])
seqs |= env["stock.picking.type"].with_context(active_test=False).search([]).mapped("sequence_id")  # noqa: F821
print("\nSequences reset to 1:")
for seq in seqs:
    seq.write({"number_next_actual": 1})
    seq.date_range_ids.write({"number_next_actual": 1})
    print("  %-40s %s" % (seq.name, seq.code or ""))

# ---------------------------------------------------------------------------
# Carriers: forget test-system state. Environments are switched to Live by
# hand later, together with the live credentials.
# ---------------------------------------------------------------------------
carriers = env["delivery.carrier"].with_context(active_test=False).search(  # noqa: F821
    [("delivery_type", "in", ["apc", "dpd_local"])])
for c in carriers:
    vals = {}
    if c.delivery_type == "apc":
        vals["apc_tracking_polled_at"] = False
    if c.delivery_type == "dpd_local":
        vals.update(dpd_local_access_token=False, dpd_local_refresh_token=False,
                    dpd_local_token_expiry=0)
    c.sudo().write(vals)
print("\nCarrier test state cleared: %s" % ", ".join(carriers.mapped("name")))

# ---------------------------------------------------------------------------
# Test customers: archive, so nothing that still points at them breaks.
# ---------------------------------------------------------------------------
if TEST_PARTNER_IDS:
    partners = env["res.partner"].browse(TEST_PARTNER_IDS).exists()  # noqa: F821
    partners.write({"active": False})
    print("Archived test customers: %s" % ", ".join(partners.mapped("display_name")))

# ---------------------------------------------------------------------------
# Finish
# ---------------------------------------------------------------------------
print("\nMaster data left (compare with staging):")
for model in ("res.partner", "res.users", "product.template", "stock.warehouse",
              "partner.cost.centre", "hs.code", "hr.employee"):
    if model in env:  # noqa: F821
        print("  %-25s %6d active" % (model, env[model].sudo().search_count([])))  # noqa: F821

if COMMIT:
    cr.commit()
    print("\nCOMMITTED. Restart Odoo, then check: no orders/invoices/pickings, "
          "stock at zero, first new order gets TR00001 / GI00001 / GO00001.")
else:
    cr.rollback()
    print("\nDRY RUN finished: all changes ROLLED BACK. Nothing was changed.")
