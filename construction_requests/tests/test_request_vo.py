# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestRequestVariationOrder(TransactionCase):
    """A Variation Order is a request like the others: raised on a project,
    numbered per project, reviewed and approved with the buttons."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company

        def user(login, *xmlids):
            return cls.env['res.users'].with_context(
                no_reset_password=True).create({
                    'name': login.replace('_', ' ').title(),
                    'login': login,
                    'company_id': cls.company.id,
                    'company_ids': [Command.set(cls.company.ids)],
                    'group_ids': [Command.set(
                        [cls.env.ref('base.group_user').id]
                        + [cls.env.ref(x).id for x in xmlids])],
                })
        cls.requester = user('vo_req_qs', 'construction_requests.group_request_user')
        cls.reviewer = user('vo_req_pe', 'construction_requests.group_request_pe_review')
        cls.approver = user('vo_req_appr', 'construction_requests.group_request_approver')
        cls.vo_type = cls.env.ref('construction_requests.request_type_vo')
        cls.tower = cls.env['project.project'].create({
            'name': "Cedar Tower", 'company_id': cls.company.id})
        cls.marina = cls.env['project.project'].create({
            'name': "Marina", 'company_id': cls.company.id})

    def _vo(self, project, description):
        request = self.env['construction.request'].with_user(self.requester).create({
            'request_type_id': self.vo_type.id,
            'project_id': project.id,
            'description': description,
            'amount': 12500.0,
        })
        request.action_submit()
        return request

    def test_the_type(self):
        vo = self.vo_type
        self.assertEqual(vo.code, 'VO')
        self.assertTrue(vo.open_for_new)
        self.assertEqual(vo.numbering, 'per_project')
        self.assertTrue(vo.needs_pe_review)
        self.assertFalse(vo.needs_hr_review)

    def test_numbered_per_project_and_approved_with_the_buttons(self):
        first = self._vo(self.tower, "VO-01 extra tiling")
        second = self._vo(self.tower, "VO-02 omit the canopy")
        elsewhere = self._vo(self.marina, "VO-01 pergola")
        self.assertTrue(first.reference.endswith('/VO/001'), first.reference)
        self.assertTrue(second.reference.endswith('/VO/002'), second.reference)
        self.assertTrue(elsewhere.reference.endswith('/VO/001'),
                        elsewhere.reference)
        self.assertIn("Cedar Tower", first.reference)
        self.assertEqual(first.state, 'pe_review')
        first.with_user(self.reviewer).action_pe_review()
        self.assertEqual(first.state, 'to_approve')
        first.with_user(self.approver).action_approve()
        self.assertEqual(first.state, 'approved')
        self.assertEqual(first.amount, 12500.0)
