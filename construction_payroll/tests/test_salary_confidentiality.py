# -*- coding: utf-8 -*-
from lxml import etree

from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install', 'construction_payroll_salary_confidentiality')
class TestSalaryConfidentiality(TransactionCase):
    """The basic hourly rate field is gone, overtime is still priced on the
    basic wage. The Construction HR Admin group sees no Hourly Cost of office
    staff: not in a read, not on the form, nor in an export. (The chatter is
    not covered on Odoo 20: it writes tracked changes into the message text.)"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hr_admin_group = cls.env.ref(
            'construction_attendance.group_construction_hr_admin', raise_if_not_found=False)
        cls.company = cls.env.company
        cls.company.write({
            'construction_ot_days_per_month': 30, 'construction_ot_hours_per_day': 8,
            'construction_ot_factor_regular': 1.25, 'construction_ot_factor_off': 1.5,
        })
        Employee = cls.env['hr.employee'].with_company(cls.company)
        cls.office = Employee.create({
            'name': 'Construction Confidential Office',
            'employee_type_id': cls.env.ref('hr.contract_type_employee').id,
            'wage': 7200, 'hourly_cost': 30.0,
        })
        cls.worker = Employee.create({
            'name': 'Construction Confidential Worker',
            'employee_type_id': cls.env.ref('construction_payroll.employee_type_worker').id,
            'wage': 2400, 'l10n_ae_other_allowances': 600,
            'construction_overtime_eligible': True, 'hourly_cost': 12.5,
        })
        # As a typical HR Admin user: Payroll / Officer is what lets
        # anyone read the wage at all, so without it an export stops on access.
        groups = ('base.group_user,hr.group_hr_user,hr_payroll.group_hr_payroll_user,'
                  'base.group_allow_export')
        if cls.hr_admin_group:
            groups += ',construction_attendance.group_construction_hr_admin'
        cls.restricted = new_test_user(
            cls.env, login='construction_conf_hr_admin', groups=groups, company_id=cls.company.id)
        cls.staff_payroll = new_test_user(
            cls.env, login='construction_conf_staff_payroll',
            groups=groups + ',construction_payroll.group_staff_payroll', company_id=cls.company.id)

    def _need_hr_admin(self):
        if not self.hr_admin_group:
            self.skipTest("construction_attendance is not installed: no Construction HR Admin group")

    # -- the basic hourly rate ------------------------------------------
    def test_basic_hourly_rate_field_is_gone(self):
        self.assertNotIn('construction_hourly_rate', self.env['hr.employee']._fields)

    def test_overtime_still_priced_on_the_basic_wage(self):
        # 2,400 basic over 30 x 8 = 10 an hour; the 600 allowance is not in it.
        self.assertAlmostEqual(self.worker.construction_ot_rate_regular, 12.5)
        self.assertAlmostEqual(self.worker.construction_ot_rate_off, 15.0)
        self.assertAlmostEqual(self.worker.construction_gross_salary, 3000.0)
        self.assertFalse(self.office.construction_ot_rate_regular, "not overtime eligible: no rate")

    # -- read -----------------------------------------------------------
    def test_restricted_user_reads_no_hourly_cost_of_office_staff(self):
        self._need_hr_admin()
        rows = {r['id']: r for r in (self.office | self.worker).with_user(self.restricted)
                .web_read({'hourly_cost': {}, 'construction_hide_salary': {}})}
        self.assertEqual(rows[self.office.id]['hourly_cost'], 0.0)
        self.assertTrue(rows[self.office.id]['construction_hide_salary'])
        self.assertEqual(rows[self.worker.id]['hourly_cost'], 12.5, "workers are not hidden")
        self.assertFalse(rows[self.worker.id]['construction_hide_salary'])

    def test_staff_payroll_user_reads_the_hourly_cost(self):
        self._need_hr_admin()
        row = self.office.with_user(self.staff_payroll).web_read({'hourly_cost': {}})[0]
        self.assertEqual(row['hourly_cost'], 30.0)

    # -- export ---------------------------------------------------------
    _EXPORT = ['name', 'wage', 'hourly_cost', 'version_id/wage', 'job_title']

    def test_export_leaves_office_staff_salary_empty(self):
        self._need_hr_admin()
        self.office.job_title = 'Office Engineer'
        rows = (self.worker | self.office).with_user(self.restricted).export_data(self._EXPORT)['datas']
        self.assertEqual([row[0] for row in rows],
                         ['Construction Confidential Worker', 'Construction Confidential Office'], "order kept")
        worker, office = rows
        self.assertEqual(office[1:4], ['', '', ''], "wage, hourly cost and the contract's wage")
        self.assertEqual(office[4], 'Office Engineer', "the other columns are exported")
        self.assertEqual([float(v) for v in worker[1:4]], [2400.0, 12.5, 2400.0], "workers are not hidden")

    def test_staff_payroll_user_exports_the_salary(self):
        self._need_hr_admin()
        row = self.office.with_user(self.staff_payroll).export_data(self._EXPORT)['datas'][0]
        self.assertEqual([float(v) for v in row[1:4]], [7200.0, 30.0, 7200.0])

    # -- form -----------------------------------------------------------
    def test_form_hides_hourly_cost_behind_the_salary_flag(self):
        arch = etree.fromstring(self.env['hr.employee'].get_view(view_type='form')['arch'])
        nodes = arch.xpath("//div[@name='hourly_cost'] | //label[@for='hourly_cost']")
        self.assertTrue(nodes, "Hourly Cost is on the employee form")
        for node in nodes:
            self.assertEqual(node.get('invisible'), 'construction_hide_salary', etree.tostring(node))
