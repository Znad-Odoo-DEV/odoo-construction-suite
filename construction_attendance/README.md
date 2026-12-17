# Construction Attendance

Odoo 20 module that pulls punches from BioCloud biometric devices and turns them
into daily attendance, worked hours and overtime per employee.

## Features

- Fetches punches from a BioCloud-compatible API (scheduled action every 10 minutes, a
  quick sync every 2 minutes for the newest punches, a nightly re-sync of the
  late ones, plus a manual "Sync BioCloud Data" button per day). The syncs run
  as OdooBot.
- Daily attendance sheets with one line per employee: first/last punch, worked
  hours, overtime, absence, leave and missing check-out flags.
- Machine configuration: maps each device (by serial number) to a project, so
  punches are booked to the right site.
- Mirrors punches into `hr.attendance` (daily scheduled action, and today alone every
  hour: today's check-in with no check-out stays open, so the employee shows present
  on the Employees cards until the check-out punch arrives) and generates
  project timesheet lines from them, priced at the employee's salary of the
  line's period (gross / 30 / hours per day), overtime at the company's factor.
  Hours typed on a project for an employee who punched that day are refused.
- Manual edits of a punch lock the line against later syncs and notify HR.
- Time Off approval emails: a first and second approval email (editable before
  sending) that can be attached to leave types.
- Attendance dashboard and pivot/graph analysis.
- Office or labour is read from Odoo's own *Employee Type* on each line: *Office Staff*
  when the employee has Odoo's Employee or Business Leader type, *Labour* for the Worker type that
  `construction_payroll` adds, any other type or none. It replaces the former Staff and
  Head office staff fields.
- Groups: Time Keeper (labour lines of the user's companies) and Construction HR Admin
  (every line of the companies selected in the company switcher, office staff included,
  and the lines with no employee).
- The daily project timesheet run keeps a task set by hand on an attendance hours line.
- Machines that send to Odoo: a fingerprint machine can post its punches straight to
  Odoo over ZKTeco ADMS (routes `/iclock/cdata`, `/iclock/getrequest`,
  `/iclock/devicecmd`, `/iclock/fdata`) instead of through BioCloud, one machine at a
  time (switch *Sends to Odoo (ADMS)* on the machine). Only an active machine with the
  switch is answered. Every punch is kept once in **Device Punches**; the day's line is
  rebuilt from both sources. Employees with a badge are sent to those machines from
  Odoo (a command queue, a **Send Employees to Machine** button and a **Machine
  Commands** list); fingerprints are enrolled at the machine.
- Punch log: every BioCloud punch is kept in Device Punches too. Punches stamped with a
  wrong machine clock are kept apart as *Wrong Clock* and reported per machine; a badge
  that matches no employee is reported.
- Machine information: model, install date, responsible and warranty by hand; firmware,
  users, fingerprints, faces and IP read from the machine's ADMS poll; counters and a
  status (Clock Wrong, Silent, No Check-Outs Today, Out of Use, Working).
- Alerts: a machine with no punch on a working day after the alert hour is marked
  *Silent* and the time keepers and HR administrators are notified once; a BioCloud sync
  that keeps failing is reported. A daily follow-up lists the day before's missing
  check-outs and the employees absent several working days in a row (setting).
- Late arrival and early leave minutes on each line, from the working schedule read in
  the site time zone (Odoo 20 keeps none on a schedule), with a grace setting; a project
  can carry its own *Site Working Hours*.
- Night shift: a working schedule marked *Night Shift* writes a night as one line.
- Several sites in one day: the share of time on each project is stored and the project
  timesheet hours are split by it. Each line has a *Day Status*.
- Mobile check-in: an employee checks in from the Odoo attendance button (also in the
  mobile app) and picks the project; a project can hold its site coordinates and radius,
  and the line is flagged Inside Site, Outside Site, No Location or Site Not Set (the
  check-in is never refused). A device punch always wins over a mobile one.
- Public holidays are read from the one place `construction_payroll` reads them.
- Project timesheets are written one day at a time, each day in its own transaction; the
  daily run writes the last days and the older days whose punches changed. A run stopped
  by the scheduled action's time limit goes on from the next day owed, and the lines of
  an archived employee or of a company the run is not in are left as they are.
- The attendance dashboard is readable in Odoo's dark mode.

## Dependencies

- Odoo 20: `hr_attendance`, `hr_holidays`, `hr_timesheet`, `project`, `mail`.
- `construction_payroll` (in this repository), which in turn needs
  Odoo Enterprise `hr_payroll`.
- Python package `requests`.

## Configuration

Nothing is preconfigured. Open **Settings > Construction Attendance** and enter the
BioCloud API URL and token. Other parameters (system parameters under
`construction_attendance.*`): `api_timeout`, `fetch_batch_days`, `fetch_days_back`,
`late_grace_minutes`, `push_max_age_days`.
Create a machine record for each device and choose its project. To send a machine's
punches to Odoo instead, point its Cloud Server setting at your Odoo (HTTPS) and turn on
*Sends to Odoo (ADMS)* on its record.
The recipients of the two approval email templates are empty by default: set them
on the templates (Settings > Technical > Email Templates) or type them in the
window that opens on approval. Then choose the templates on the leave types.
Set the **Site Timezone** in Settings (the timezone where the punch machines are installed); when it is
empty the company's timezone is used, then UTC.

## License

LGPL-3
