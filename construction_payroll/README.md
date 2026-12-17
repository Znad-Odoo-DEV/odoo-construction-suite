# Construction Payroll

Attendance-driven payroll for construction companies, for Odoo 20 Enterprise.
It sits on top of Odoo Payroll and the UAE payroll localisation and adds the
monthly flow construction labour and staff need: attendance in, payslips and
salary batches out.

## What it does

- **Classification** by Odoo's own Employee Type: Odoo's *Employee* and
  *Business Leader* types are office, engineer and management staff (staff sheet, no overtime); the *Worker* type this
  module adds, every other type and no type at all are paid like labour. A new
  hire gets the Worker type. The rules, sheets and dashboard read Employee Type
  itself; no copy of it is kept on the employee (its *Office Staff* flag is read
  from the type each time, for the access rules of payroll officers who may not
  read the type: on Odoo 20 only HR managers may).
- **Attendance sheets** for labour (built from `hr.attendance` and `hr.leave`)
  and for office staff, with Odoo's Public Holidays, the weekly off day,
  sick-leave pay ratios and a review step for advance days. A public holiday
  counts on a day when it covers that day's midday. A day without a punch that
  the attendance module marks with a machine problem is paid whole, without
  overtime, until HR corrects it. Last month's days worked on the staff sheet
  leave out the days of an approved leave the employee did not work.
- **Payslips** with daily lines, regular and off-day overtime, and a
  per-project cost split of salary and overtime.
- **Overtime rates** derived from the basic wage and company-level factors,
  not typed per employee. The project hour is Odoo's own Hourly Cost; there is
  no separate basic hourly rate field.
- **Salary batches** (WPS or cash) that post one journal entry on the
  employee's analytic account; a project's labour is what its timesheets cost,
  so the salary is not charged to the projects a second time.
- **Employee expenses**: advances with installments, fines and deductions,
  leave and ticket expenses, on-hold amounts and end-of-service settlements,
  whose service runs from the first day of the employee's continuous service
  (a renewed contract keeps the years before it, a rehire after a break starts
  again).
- **Salary attachment types** (additions and deductions) and Salary
  Adjustments picked up by the payslip.
- **Leave days and the advance**: a Friday or a public holiday inside an
  approved leave is paid when the employee worked the days either side of it;
  the advance is withheld from an employee on approved leave (other than sick
  leave) on the days it pays, the sheet shows which advance days are granted,
  and the payslip note says why one was not.
- **Payroll dashboard** with KPI cards and charts, readable in dark mode.
- **Security**: separate Officer and Manager groups for labour and staff
  payroll and attendance, plus multi-company record rules. The salary of office
  staff (wage, allowances, overtime rates and Hourly Cost) is hidden from the
  HR Admin group in reads, on the form and in exports. Not in the chatter on
  Odoo 20: it writes a tracked change into the text of its message.

## Requirements

- Odoo 20.0 Enterprise
- Modules: `hr_payroll`, `l10n_ae_hr_payroll`, `project`, `account`

## Installation

1. Put this repository on your Odoo 20 addons path: every module it depends on here is in it.
2. Update the apps list and install **Construction Payroll**.
3. On each company, set the payroll code, period start day and salary journal.
4. Under *Configuration*, set the expense types' accounts per company.

## License

LGPL-3
