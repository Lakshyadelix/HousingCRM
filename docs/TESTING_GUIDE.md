# HousingCRM: manual testing guide (M0 → M12)

A click-by-click script for checking everything by hand, in the order it was built. Each step says **what to do**
and **what you should see**. Tick the boxes as you go; anything that doesn't match is a bug, so note the step number.

Total time is roughly 60–80 minutes. You can stop after any milestone.

> The automated suite (196 tests) already covers these behaviours. This guide is for *you* to see them working and to judge the UX.

---

## 0. Before you start (5 min)

Run each of these in PowerShell from the `CRM` folder.

- [ ] **0.1** Install or refresh packages:
  ```powershell
  .\.venv\Scripts\python.exe -m pip install -r requirements.txt
  ```
- [ ] **0.2** Run the automated tests. Expect `196 passed`.
  ```powershell
  .\.venv\Scripts\python.exe -m pytest
  ```
- [ ] **0.3** Build a fresh demo database. Expect "Migrations applied: 001_initial_schema, ... 005_tenant_portal" and "Demo data loaded."
  ```powershell
  .\.venv\Scripts\python.exe -m app.cli reset --yes
  ```
- [ ] **0.4** Start the server. Leave this window open; the request log lines appear here.
  ```powershell
  .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
  ```

**Demo logins** (local testing only). The passwords are in `DEMO_USERS` and `DEMO_TENANT_LOGIN` in [app/seed.py](../app/seed.py).

| Role | Email |
|---|---|
| admin | `admin@example.com` |
| manager | `manager@example.com` |
| viewer | `viewer@example.com` |
| tenant (portal) | `amara.okafor@example.com` |

Tip: use a normal window for admin and a private/incognito window for the other roles, so you can stay logged in as two people at once.

---

## M0: Walking skeleton

- [ ] **M0.1** Open <http://localhost:8000/health>. You should see JSON with `"status": "ok"`, `"version": "1.0.0"` and `"schema_version": "002"`. No login is needed.
- [ ] **M0.2** Open <http://localhost:8000/>. You are sent to the **login page**: everything else needs a login since M3.
- [ ] **M0.3** Watch the server window. Each request prints a line like `GET /health -> 200 in 3ms user=-` (added in M8).

## M1: Data model & migrations

- [ ] **M1.1** In a second PowerShell window, run the command below. It should list 3 properties, 8 units, 8 tenants, 5 leases, 41 rent_charges, 37 payments, 8 maintenance_requests and 3 users. (Charge and payment counts can shift by a few depending on today's date.)
  ```powershell
  .\.venv\Scripts\python.exe -m app.cli status
  ```
- [ ] **M1.2** Run `migrate` and expect "none (already up to date)", because migrations only run once.
  ```powershell
  .\.venv\Scripts\python.exe -m app.cli migrate
  ```
- [ ] **M1.3** *(Optional)* Open `data/housingcrm.db` in [DB Browser for SQLite](https://sqlitebrowser.org/) and look at the tables. Try editing an `audit_log` row and saving: the database refuses ("audit_log is append-only"). Close DB Browser afterwards so it doesn't lock the file.

## M3: Login & roles (done before M2 because you need a login to see anything)

- [ ] **M3.1** Log in with a wrong password for `viewer@example.com`. You should see "Invalid email or password." and stay on the login page.
- [ ] **M3.2** Log in as **admin**. You land on the **Dashboard** with a "Welcome, Alex Admin." message that disappears when you refresh.
- [ ] **M3.3** The top bar shows Dashboard, Tenants, Properties, Units, Leases, Rent, Maintenance, Data, **Users** and **Audit**, plus your name, an *admin* badge and **Log out**.
- [ ] **M3.4** In a private window, log in as **viewer**. There are no Users or Audit links, and no "+ New ..." or Edit buttons anywhere.
- [ ] **M3.5** As viewer, type <http://localhost:8000/tenants/new> into the address bar. You should get a **403** page ("You don't have permission...").
- [ ] **M3.6** As viewer, open <http://localhost:8000/users>. Again a 403.
- [ ] **M3.7** As **admin**, go to **Users → + New user** and create `test.manager@example.com` with role *manager* and a password of 8+ characters. It appears in the list.
- [ ] **M3.8** Edit that user, untick **Active** and save. In the private window, log out and try to log in as them: it's refused.
- [ ] **M3.9** Edit your own admin user and try to untick **Active**. It's refused ("You can't deactivate your own account").
- [ ] **M3.10** Click your name (top right) → **Account** → change password, using a wrong current password first (rejected), then correctly. Log out and back in with the new password, then change it back so `seed.py` stays accurate.
- [ ] **M3.11** *Lockout:* in the private window, enter a wrong password 5 times for `viewer@example.com`, then the right one. You should see "Too many failed attempts. Try again in 15 minutes." (To undo it straight away, run `reset --yes` later, or just wait 15 minutes.)
- [ ] **M3.12** Log out. You are back on the login page, and pressing the browser's Back button then refreshing sends you to login again.

## M2: Properties, units & tenants (logged in as admin)

- [ ] **M2.1** **Tenants:** 8 demo tenants, 20 per page. Type `hugh` in the search box. Without pressing Enter, the list narrows to Ben and Chloe Hughes, and the URL updates.
- [ ] **M2.2** Set the status filter to *Former*. Only Harry Walsh is shown.
- [ ] **M2.3** **+ New tenant**: submit it empty. Red messages appear under First name and Last name, and nothing is saved.
- [ ] **M2.4** Enter First "Test", Last "Person", email `not-an-email` and save. You get an email format message, and the values you typed are kept.
- [ ] **M2.5** Fix the email (`test.person@example.com`) and save. You go to the tenant page with a "Tenant created." message.
- [ ] **M2.6** Create another tenant with the *same* email. You get "Another tenant already uses this email address."
- [ ] **M2.7** **Edit** Test Person, change the phone number and save. The new phone is shown.
- [ ] **M2.8** **Archive** Test Person and confirm the pop-up. Their status becomes *Former*, and they are still in the list.
- [ ] **M2.9** **Properties → + New property** "Test Block", 1 Test St, Leeds, postcode `LS1 1AA`. Then on its page click **+ Add unit** "Flat 1", 2 bedrooms, market rent `950`, and save.
- [ ] **M2.10** Try adding a second "Flat 1" to Test Block. You get "This property already has a unit with that label."
- [ ] **M2.11** Open **Riverside Court** and click **Delete**. It's refused: "This property still has units. Remove or reassign them first." Then open your Test Block's Flat 1 and **Delete** it, then delete Test Block itself. Both work, because they have no leases or history.
- [ ] **M2.12** Open a missing page such as <http://localhost:8000/tenants/9999>. You get a friendly **404** page, still showing the nav.

## M4: Audit log (admin)

- [ ] **M4.1** Open any tenant you edited in M2 (search "Test"). The **History** panel at the bottom shows *Create*, *Update* (phone: old → new) and *Archive*, each with your name and the time.
- [ ] **M4.2** Edit the tenant again, change nothing, and save. **No** new history entry appears.
- [ ] **M4.3** **Audit** (top nav): filter by *Record type = User*. You see the logins, logouts and failed logins from M3, with IP addresses.
- [ ] **M4.4** Filter by *Action = Update* and a date range of today. Only today's updates are shown.
- [ ] **M4.5** Find the "create user" entry from M3.7. The password is never shown: there is no password field, or it shows only `•••`.
- [ ] **M4.6** As **manager** (private window), open <http://localhost:8000/audit>. You get a 403, because the audit log is admin-only.

## M5: Leases & rent (admin or manager)

**Explore the demo ledger first**
- [ ] **M5.1** **Rent** (top nav): 3 leases in arrears totalling **£6,100.00**. Dev Patel owes £4,500.00 (3 months, red row because >30 days), Amara Okafor £950.00, and Ben & Chloe Hughes £650.00.
- [ ] **M5.2** Click Dev's lease. The **Rent statement** lists every month's charge and payment, with the balance column ending at £4,500.00, matching the red *Balance owed* box.
- [ ] **M5.3** Click **Generate due rent charges** on the Rent page. The message should say "0 new rent charges created": it's already up to date, and clicking again never duplicates.

**Full lease lifecycle**
- [ ] **M5.4** **Units → Riverside Court — Flat 3** (vacant) → **+ New lease**. The unit is pre-selected and the rent pre-filled with the market rent.
- [ ] **M5.5** Tick **Grace Liu** (prospect) and set the start date to the **1st of two months ago** (e.g. if today is 1 Dec, use 1 Oct). Leave the end blank and use due day 1. Save. The lease is a **Draft** with a £0.00 balance and no statement.
- [ ] **M5.6** Try **Record a payment**: there's no form yet, and the page says to activate first.
- [ ] **M5.7** **Edit** the draft and set Deposit to `1250`. It saves fine, because drafts are editable.
- [ ] **M5.8** **Activate** it. Three monthly charges appear (two months ago, last month, this month), the balance is **£3,750.00**, and the Edit button disappears.
- [ ] **M5.9** Open the unit (link in Terms). It's now **Occupied**. Open Grace Liu: she's now **Active**, with the lease listed on her page.
- [ ] **M5.10** Record a payment of `2000` by card with reference "TEST". The balance becomes **£1,750.00**, and the statement shows the payment with the running balance.
- [ ] **M5.11** **Rent** page: Grace now appears. Her *oldest unpaid* is **last month's** due date, not the first month, because payments clear the oldest charge first.
- [ ] **M5.12** Back on **Units → Flat 3 → + New lease**: create another draft for the same unit with any tenant and try to **Activate** it. You get "That unit already has an active lease. End it first."
- [ ] **M5.13** Try **Archive** on Grace Liu. It's refused: "This tenant is on an active lease."
- [ ] **M5.14** On Grace's lease, **End lease** with the end date set to the **last day of last month** and *Terminated early* ticked. The status becomes **Terminated**, this month's charge disappears from the statement, the balance becomes **£500.00**, the unit is **Vacant** again, and Grace is **Former**.
- [ ] **M5.15** The lease **History** panel shows create, update, activate, rent charged, payment and terminate (including "charges removed after end: 1").

## M6: Maintenance (admin or manager)

- [ ] **M6.1** **Maintenance** opens the **board**: columns Open, Assigned, In progress, On hold and Resolved. Four cards are red-edged with an *Overdue* badge: "Boiler not heating water" (emergency, 24h SLA), "Damp patch after roof leak" (high, 72h), "Smoke alarm check" (medium, open 10 days on a 7-day SLA) and, in Resolved, "Mice reported in hallway" (fixed, but after its deadline). "Kitchen tap dripping" (low, 14-day SLA) and "Bedroom socket sparking" (reported yesterday) are still within target. The SLA targets are listed above the board.
- [ ] **M6.2** Tick **Overdue only** and click Filter. Only overdue cards remain. Then try Priority = *Emergency*, then a property, and clear the filters.
- [ ] **M6.3** Click **List view**. You get a table sorted overdue-first, then by priority. Set Status = *Closed*: "Fridge not cooling" appears (closed items aren't on the board).
- [ ] **M6.4** **+ Log request**: unit Station Lofts — Loft A, reported by Femi Adeyemi, title "Window won't close", category Structural, priority High. Save. It's **Open**, and the Work log says "Request logged (high priority, SLA 72h)".
- [ ] **M6.5** **Move to…** offers only Assigned, In progress, On hold, Resolved and Cancelled; there is no *Closed*. Choose **Assigned** with the "Assigned to" box empty. You get "Status not changed: Required when assigning."
- [ ] **M6.6** Assign to "Glaze Co" with the note "Booked for Thursday". It's now Assigned, and the work log shows the move, the contractor and your note.
- [ ] **M6.7** Move to **In progress**, then **Resolved**. *Resolved* now shows a timestamp.
- [ ] **M6.8** Move back to **In progress** (re-open). *Resolved* goes back to "—". Then resolve again and choose **Closed**. The page says "no further changes" and the Edit button is gone.
- [ ] **M6.9** Add a note on any open request with the box at the bottom. It appears in the work log with your name.
- [ ] **M6.10** **Edit details** of an open request: set Cost to `185.50` and change priority. The cost shows as £185.50 and the SLA due time moves with the new priority.
- [ ] **M6.11** Open **Units → Riverside Court — Flat 2**. Its maintenance requests are listed at the bottom.
- [ ] **M6.12** As **viewer**: the board is visible, but there's no "+ Log request", no "Move to…" form and no note box.

## M7: Dashboard (any role)

- [ ] **M7.1** **Dashboard**: six KPI cards. Write down **Arrears owed** and **Collected, last 90 days**.
- [ ] **M7.2** The four charts draw: charged vs collected bars for 12 months, arrears by age (horizontal), maintenance by status (doughnut) and by category. If they're blank, check the internet connection (Chart.js loads from a CDN); the KPI numbers still work offline.
- [ ] **M7.3** Hover a bar or doughnut slice and a tooltip appears with the value.
- [ ] **M7.4** **All properties → Oak Lane House**. The occupancy becomes 1 of 1 (100%), the rent roll £1,800.00, and arrears £0.00.
- [ ] **M7.5** Go to Dev Patel's lease and record a payment of `1500`. Back on the Dashboard (all properties), **Arrears owed** dropped by £1,500.00 and the collection % went up.
- [ ] **M7.6** *Leases ending in the next 60 days* lists any fixed-term lease due to end soon, or says none do. To see one, edit nothing: just note what it shows.
- [ ] **M7.7** The same numbers as JSON: <http://localhost:8000/api/reports/summary>.

## M8: Import, export, backups, errors (admin)

**Export**
- [ ] **M8.1** **Tenants → Export CSV**. A file `housingcrm-tenants-<date>.csv` downloads. Open it in Excel or LibreOffice: one row per tenant, and names with accents (if any) display correctly.
- [ ] **M8.2** **Data** page → export **Leases**. The `balance` column is in pounds and Dev's matches his lease page.

**Import**
- [ ] **M8.3** **Data → Import**: choose *Tenants*, pick [docs/samples/tenants_import_sample.csv](samples/tenants_import_sample.csv), tick **Dry run** and upload. You should see "3 of 7 tenants would be imported, 4 rows rejected", with lines 3 (first name), 4 (email), 5 (date of birth) and 7 (duplicate email). **Tenants** list: nothing new yet.
- [ ] **M8.4** Upload the same file **without** Dry run. 3 imported. Search Tenants for "Quinn", "Mensah" and "Fischer": all three are there, and Zoë's accent is intact.
- [ ] **M8.5** Open Zoë Quinn. Her History shows a *Create* entry by you, because imports are audited like manual edits.
- [ ] **M8.6** As **viewer**, the Data page shows exports but says importing needs a manager or admin.

**Backup and restore**
- [ ] **M8.7** **Data → Download backup**. A `housingcrm-backup-<time>.db` file downloads, and a copy appears in `data/backups/`.
- [ ] **M8.8** From the command line, take a backup to a known name:
  ```powershell
  .\.venv\Scripts\python.exe -m app.cli backup --to data\backups\before-test.db
  ```
- [ ] **M8.9** In the app, archive a tenant or record a payment (any visible change).
- [ ] **M8.10** Stop the server (`Ctrl+C` in its window), then restore. It prints "Previous database saved to ..." and "Restored ...".
  ```powershell
  .\.venv\Scripts\python.exe -m app.cli restore data\backups\before-test.db --yes
  ```
- [ ] **M8.11** Start the server again (step 0.4) and log in. The change from M8.9 is gone; everything else is as it was at M8.8.
- [ ] **M8.12** Try restoring a file that isn't a backup, e.g. `README.md`. You get "Error: ..." and nothing is changed.
  ```powershell
  .\.venv\Scripts\python.exe -m app.cli restore README.md --yes
  ```

**CLI import / export**
- [ ] **M8.13** Export maintenance to a file and check it reports how many rows it wrote:
  ```powershell
  .\.venv\Scripts\python.exe -m app.cli export maintenance --to data\maintenance.csv
  ```
- [ ] **M8.14** Dry-run the sample import from the CLI. It prints the same line-by-line errors as the web page.
  ```powershell
  .\.venv\Scripts\python.exe -m app.cli import tenants docs\samples\tenants_import_sample.csv --dry-run
  ```

**API docs**
- [ ] **M8.15** While logged in, open <http://localhost:8000/docs>. Every area is listed (tenants, properties & units, leases & rent, maintenance, reports). Expand `GET /api/rent/arrears` → *Try it out* → *Execute* and you get the arrears JSON.

---

## M9: Hosting (production + demo mode, on your PC)

- [ ] **M9.1** Close your normal server, then run the one-line command under *Try production mode on your PC* in [DEPLOYMENT.md](DEPLOYMENT.md). Open <http://localhost:8100>.
- [ ] **M9.2** You see the yellow demo banner, and the login page lists the manager, viewer and tenant demo logins (not admin).
- [ ] **M9.3** Log in as manager. DevTools (F12) → **Network** → click the page request → **Response Headers** include `content-security-policy`, `x-frame-options: DENY` and `x-content-type-options: nosniff`. The **Console** shows no red CSP errors and the dashboard charts draw.
- [ ] **M9.4** Try changing the manager's password (name → Account): you get "This is a shared demo account".
- [ ] **M9.5** Log in as admin with the password you put in the command. Then stop the server (`Ctrl+C`), start it again, and any record you edited is back to the demo version.

## M10: Email reminders (manager or admin)

- [ ] **M10.1** Click **Outbox** in the top nav, then **Run reminders now**. The message says how many rent reminders and repair alerts were queued, and they show as *sent*.
- [ ] **M10.2** Open a rent reminder: it's addressed to the tenant, shows the balance and the oldest unpaid date. The one to Amara also links to her portal statement (she has a portal login).
- [ ] **M10.3** Open a repair alert: it went to the manager and admin, and links to the request.
- [ ] **M10.4** Click **Run reminders now** again: 0 queued. Nothing is ever sent twice.
- [ ] **M10.5** Open a lease in arrears: its **Emails** panel lists its reminder.
- [ ] **M10.6** Log in as viewer: there's no Outbox link, and <http://localhost:8000/outbox> says 403.

## M11: Documents (manager or admin)

- [ ] **M11.1** Open Amara's lease: the **Documents** panel has `tenancy-agreement-amara-okafor.pdf`. Click it: it downloads and opens as a one-page PDF.
- [ ] **M11.2** Open the repair "Damp patch after roof leak": the photo shows as a thumbnail; clicking it opens the image.
- [ ] **M11.3** Upload a photo from your PC to any repair: it appears with your name, and the **History** panel shows "Document upload".
- [ ] **M11.4** Rename a `.txt` file to `.pdf` and upload it: "Upload failed: Only PDF, PNG, JPEG or WebP files can be uploaded." (the content is checked, not the name).
- [ ] **M11.5** Delete your uploaded photo (confirm the dialog): it disappears, and History shows "Document delete".
- [ ] **M11.6** As viewer you can open files but there's no upload form or delete button.

## M12: Tenant portal

Use a private/incognito window for the tenant so you can stay logged in as staff in the other.

- [ ] **M12.1** Log in as Amara (tenant login). You land on **My home**: "Hello, Amara", her tenancy with the balance in red, her kitchen tap repair, and her tenancy agreement. The nav has only My home / Repairs / Account.
- [ ] **M12.2** Type <http://localhost:8000/tenants> in the address bar: you're sent back to the portal. Try <http://localhost:8000/portal/leases/2> (the Hughes' lease): "Page not found".
- [ ] **M12.3** Click the tenancy card: the statement lists every charge and payment, newest first.
- [ ] **M12.4** Open **Kitchen tap dripping**: you see the team's "plumber is booked" update, but not the internal note about the cost, nor "Request logged".
- [ ] **M12.5** Send a message on that repair. In the staff window, open the same repair: your message is in the Work log with a *tenant* badge.
- [ ] **M12.6** In the staff window, add a note with **Visible to tenant** ticked and another without. In the tenant window, refresh: only the ticked one appears.
- [ ] **M12.7** Tenant: **Report a repair** → a summary, tick *emergency* → **Send to the team**. Staff: it's on the Maintenance board as an *emergency* reported by Amara.
- [ ] **M12.8** Staff (manager): open tenant **Ben Hughes** → **Portal access** → **Invite to portal**. The panel shows *Invited*, and the **Emails** panel lists the invitation.
- [ ] **M12.9** Open that email (or Outbox → the invitation) and copy the link. Log out of the private window and open the link there. Choose a password (try mismatched ones first: you get an error). You land in Ben's portal with his lease and the boiler repair, and nothing of Amara's.
- [ ] **M12.10** Open the same link again: "This link doesn't work".
- [ ] **M12.11** Staff: **Switch off access** for Ben. Ben's window: refresh, and you're sent to the login page. Switch it back on and Ben can log in again.
- [ ] **M12.12** Admin: **Users** doesn't list Amara or Ben; portal logins are only managed from tenant pages.
- [ ] **M12.13** Tenant → **Account**: change the password (needs the current one). Then log in with the new one.

## Finish

- [ ] Reset to clean demo data when you're done:
  ```powershell
  .\.venv\Scripts\python.exe -m app.cli reset --yes
  ```
- [ ] Tick the **Manual** boxes in [MILESTONES.md](../MILESTONES.md) for each milestone that passed.

## Known limitations (by design, for now)
- The hosted demo (M9) resets on every restart, and so do its uploads. For real use, follow *Running it for real* in [DEPLOYMENT.md](DEPLOYMENT.md) and remove or re-password the demo users.
- Locally, emails only go to the Outbox. Real sending needs SMTP settings and a daily `send-reminders` schedule.
- Rent charges are created when someone clicks *Generate*, activates a lease, or runs `generate-rent` (schedule it daily). There is no built-in timer.
- The dashboard uses fixed 12-month and 90-day windows; only the JSON API accepts a custom `as_of` date.
- Chart.js and HTMX load from a CDN. Without internet the charts don't draw and search needs the Search button, but everything else works.
