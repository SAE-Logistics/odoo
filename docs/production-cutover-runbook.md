# Production cutover runbook

How to turn a copy of staging into production. Do the whole of part A and part B
on a throwaway copy first. Repeat them unchanged for the real build.

Decided 2026-12-28: production is a cleaned copy of staging on its own
Cloudpepper server, on Odoo 18, with one pilot client first. Staging stays as the
test system. The other clients stay in Neville until they are moved.

> **Never run the cleanup script against staging.** It deletes every order,
> delivery and invoice in the database it runs on.

## Before you start

- All finished work is merged and deployed to staging, with modules upgraded.
- The setup on staging is frozen. A change made there after the backup is not in
  production.
- DPD has approved the printed labels, if the pilot client uses DPD.

## A. Copy and isolate

1. Take a backup of staging and restore it on the new server.
2. Before doing anything else, check on the copy that nothing can reach a client:
   - System Parameters: `sae_mail.mode`, `sae_mail.allowlist` and
     `sae_mail.redirect_to` still redirect outgoing email.
   - Delivery Methods: APC is on training and DPD is on sandbox.
   - No webhook, n8n flow or MySAE portal points at the copy.
3. Note the active totals on staging for customers, products, warehouses, cost
   centres, HS codes and employees. They are compared in part B.

## B. Clean

The commands need the repo checkout, the Odoo config file and the name of the
**copied** database.

1. Dry run. Everything is rolled back at the end:

   ```bash
   echo "exec(open('tools/clean_test_data.py').read())" | \
       odoo-bin shell -c <odoo.conf> -d <copied_db> --no-http | tee cleanup-dry-run.txt
   ```

2. Read the output. Stop if anything real is listed as `DELETED` or `ARCHIVED`.
   - `[last edited by ...]` marks a demo record somebody changed. SAE may have
     reused it. To keep it, add its XML ID to `KEEP_XMLIDS` in the script.
   - To keep a portal login, add it to `KEEP_LOGINS`.
   - Lines under "Not deleted" say which real record still uses the item.
   - "left in place" counts demo records the script does not handle.
   - "Master data left" must match staging, less the approved removals.
3. Change the script by PR if needed, then repeat the dry run.
4. Take a backup of the copy. Stop Odoo, then commit:

   ```bash
   echo "exec(open('tools/clean_test_data.py').read())" | \
       CLEANUP_COMMIT=1 CLEANUP_DB=<copied_db> \
       odoo-bin shell -c <odoo.conf> -d <copied_db> --no-http | tee cleanup-commit.txt
   ```

5. Upgrade everything, then start Odoo:

   ```bash
   odoo-bin -c <odoo.conf> -d <copied_db> -u all --stop-after-init
   ```

6. Run the dry run again. It must find no demo or test records, apart from the
   archived and kept ones already reviewed. This proves the upgrade did not
   reload demo data.

## C. Test (throwaway copy only)

Carriers stay in test mode. Do not do this on the real production database: its
first real order and invoice must take the first numbers.

- [ ] Orders, deliveries, invoices and leads are empty. Stock is zero.
- [ ] The first Goods In, Goods Out and Transport orders are numbered 00001.
- [ ] Each order type goes through delivery, booking, label and batch invoice.
- [ ] The invoice PDF shows the right bank details, VAT number and layout.
- [ ] A MySAE login sees only its own client's records.
- [ ] Emails arrive only at the redirect address.

If unexplained leftovers remain after repeated runs, stop. Build a new database
without demo data instead and import the master data by script.

## D. Give production its own identity

1. Set the domain and `web.base.url`.
2. Generate a new database UUID and secret in `odoo-bin shell`. This signs
   everybody out and cancels any open password-reset links:

   ```python
   import uuid
   params = env["ir.config_parameter"].sudo()
   params.set_param("database.uuid", str(uuid.uuid1()))
   params.set_param("database.secret", str(uuid.uuid4()))
   env.cr.commit()
   ```

3. Delete all copied API keys, because staging's keys also work on the copy. Then
   create new ones for MySAE, n8n and MCP. Keep MCP read-only.
4. Review the internal users. Archive any that are no longer needed.
5. Set the 20% customer tax on Pallet. Merge the duplicate customers.
6. Enter SAE's real bank account on the Bank journal. The script removes Odoo's
   demo account from it.
7. Turn on daily backups stored off the server. Restore one to prove it works.

## E. Connect

| Item | Action |
|---|---|
| APC | Set the environment to live and enter the live password. Test Connection always reports success, so it proves nothing. |
| DPD | Enter the live credentials after label approval. Point the tracking webhook relay at production. |
| MySAE | Run a separate portal deployment for production. Each one talks to one Odoo. |
| BigCommerce | Only if Must Have Bins is live: create production copies of the n8n flows and stop the staging ones. |
| Label printing | Install the QZ Tray certificate on each PC and choose its printers. |
| Email | Change `sae_mail` to live sending last. |

## F. Move a client

1. Agree a time and stop entering the client's new orders in Neville.
2. Count their stock and load it as the opening quantity.
3. Finish open orders in Neville, or re-enter them in Odoo. Never have the same
   order live in both.
4. Use the first real order as the live test of each carrier. Check its label,
   tracking and charge before booking another.
5. Check every label, booking and invoice for the first few days.

To roll back, the client returns to Neville. Cancel any live carrier bookings
first.
