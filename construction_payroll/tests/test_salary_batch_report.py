# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_salary_batch_report')
class TestSalaryBatchReport(TransactionCase):
    """The Salary Batch print renders. Its cells used to carry the field
    themselves (<td t-field>), which QWeb refuses on a table cell, so the
    print failed on every batch."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.employee = cls.env['hr.employee'].create({
            'name': "Batch Report Employee", 'company_id': company.id})
        cls.project = cls.env['project.project'].create({
            'name': "Batch Report Project", 'company_id': company.id})
        cls.batch = cls.env['construction.salary.batch'].create({
            'name': "NOV-2026 Batch Report Test", 'company_id': company.id,
            'show_project_distribution': True,
        })
        cls.env['construction.payslip'].create({
            'employee_id': cls.employee.id, 'batch_id': cls.batch.id})
        cls.env['construction.salary.batch.project'].create({
            'batch_id': cls.batch.id, 'project_id': cls.project.id})

    def _render(self, batch):
        html, _ = self.env['ir.actions.report']._render_qweb_html(
            'construction_payroll.report_construction_salary_batch', batch.ids)
        return html.decode() if isinstance(html, bytes) else html

    def test_the_batch_prints_with_its_slips_and_projects(self):
        html = self._render(self.batch)
        self.assertIn("NOV-2026 Batch Report Test", html)
        self.assertIn("Batch Report Employee", html)
        self.assertIn("Batch Report Project", html)

    def test_an_empty_batch_prints_too(self):
        empty = self.env['construction.salary.batch'].create({
            'name': "DEC-2026 Empty Batch", 'company_id': self.env.company.id})
        self.assertIn("DEC-2026 Empty Batch", self._render(empty))
