# Construction Attendance

Odoo 19 module that pulls punches from BioCloud biometric devices and turns them
into daily attendance, worked hours and overtime per employee.

## Features

- Fetches punches from a BioCloud-compatible API (hourly scheduled action, plus a
  manual "Sync BioCloud Data" button per day).
- Daily attendance sheets with one line per employee: first/last punch, worked
  hours, overtime, absence, leave and missing check-out flags.
- Machine configuration: maps each device (by serial number) to a project, so
  punches are booked to the right site.
- Mirrors punches into `hr.attendance` (daily scheduled action) and generates
  project timesheet lines from them, priced at the employee's salary of the
  line's period (gross / 30 / hours per day), overtime at the company's factor.
  Hours typed on a project for an employee who punched that day are refused.
- Manual edits of a punch lock the line against later syncs and notify HR.
- Time Off approval emails: a first and second approval email (editable before
  sending) that can be attached to leave types.
- Attendance dashboard and pivot/graph analysis.
- Groups: Time Keeper (non-staff lines of the user's companies) and
  Construction HR Admin (everything).
- The daily project timesheet run keeps a task set by hand on an attendance hours line.

## Dependencies

- Odoo 19: `hr_attendance`, `hr_holidays`, `hr_timesheet`, `project`, `mail`.
- `construction_payroll` (in this repository), which in turn needs
  Odoo Enterprise `hr_payroll`.
- Python package `requests`.

## Configuration

Nothing is preconfigured. Open **Settings > Construction Attendance** and enter the
BioCloud API URL and token. Other parameters (system parameters under
`construction_attendance.*`): `api_timeout`, `fetch_batch_days`, `fetch_days_back`.
Create a machine record for each device and choose its project.
The recipients of the two approval email templates are empty by default: set them
on the templates (Settings > Technical > Email Templates) or type them in the
window that opens on approval. Then choose the templates on the leave types.
Set the **Site Timezone** in Settings (the timezone where the punch machines are installed); when it is
empty the company's timezone is used, then UTC.

## License

LGPL-3
