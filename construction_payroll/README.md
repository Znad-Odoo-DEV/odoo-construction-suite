# Construction Payroll

Attendance-driven payroll for construction companies, for Odoo 19 Enterprise.
It sits on top of Odoo Payroll and the UAE payroll localisation and adds the
monthly flow construction labour and staff need: attendance in, payslips and
salary batches out.

## What it does

- **Classification** by Odoo's own Employee Type: Employee is office and
  engineer staff (staff sheet, no overtime), Worker and every other type are
  paid like labour.
- **Attendance sheets** for labour (built from `hr.attendance` and `hr.leave`)
  and for office staff, with Odoo's Public Holidays, the weekly off day,
  sick-leave pay ratios and a review step for advance days.
- **Payslips** with daily lines, regular and off-day overtime, and a
  per-project cost split of salary and overtime.
- **Overtime rates** derived from the basic wage and company-level factors,
  not typed per employee.
- **Salary batches** (WPS or cash) that post one journal entry on the
  employee's analytic account; a project's labour is what its timesheets cost,
  so the salary is not charged to the projects a second time.
- **Employee expenses**: advances with installments, fines and deductions,
  leave and ticket expenses, on-hold amounts and end-of-service settlements.
- **Salary attachment types** (additions and deductions) and Salary
  Adjustments picked up by the payslip.
- **Leave days and the advance**: a Friday or a public holiday inside an
  approved leave is paid when the employee worked the days either side of it;
  the advance is withheld from an employee on approved leave (other than sick
  leave) on the days it pays, the sheet shows which advance days are granted,
  and the payslip note says why one was not.
- **Payroll dashboard** with KPI cards and charts.
- **Security**: separate Officer and Manager groups for labour and staff
  payroll and attendance, plus multi-company record rules.

## Requirements

- Odoo 19.0 Enterprise
- Modules: `hr_payroll`, `l10n_ae_hr_payroll`, `project`, `account`

## Installation

1. Put this repository on your Odoo 19 addons path: every module it depends on here is in it.
2. Update the apps list and install **Construction Payroll**.
3. On each company, set the payroll code, period start day and salary journal.
4. Under *Configuration*, set the expense types' accounts per company.

## License

LGPL-3
