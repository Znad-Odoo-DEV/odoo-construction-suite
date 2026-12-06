# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestBoqVariation(TransactionCase):
    """A Variation Order is priced on the approved bill, in its Variations
    bill, and a revision is refused when a module says the items are in use."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company_b = cls.env['res.company'].create({
            'name': "Northwind Builders",
            'currency_id': cls.company.currency_id.id,
        })

        def user(login, company, *xmlids):
            return cls.env['res.users'].with_context(
                no_reset_password=True).create({
                    'name': login.replace('_', ' ').title(),
                    'login': login,
                    'company_id': company.id,
                    'company_ids': [Command.set(company.ids)],
                    'group_ids': [Command.set(
                        [cls.env.ref('base.group_user').id]
                        + [cls.env.ref(x).id for x in xmlids])],
                })
        cls.manager = user('vo_manager', cls.company,
                           'construction_project.group_project_manager')
        cls.engineer = user('vo_engineer', cls.company,
                            'construction_project.group_project_engineer')
        cls.reader_b = user('vo_reader_b', cls.company_b,
                            'construction_project.group_project_reader')

        cls.project = cls.env['project.project'].create({
            'name': "Cedar Tower", 'is_construction': True,
            'company_id': cls.company.id})
        cls.other_project = cls.env['project.project'].create({
            'name': "Marina", 'is_construction': True,
            'company_id': cls.company.id})
        cls.boq = cls.env['construction.boq'].create({
            'project_id': cls.project.id,
            'company_id': cls.company.id,
            'currency_id': cls.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Block Works", 'code': '3',
                'line_ids': [Command.create({
                    'name': "Blockwork 200 mm", 'code': '3.01',
                    'quantity': 900.0, 'unit_price': 60.0})],
            })],
        })
        cls.boq.action_approve()
        cls.vo = cls._request(cls.project, 'request_type_vo',
                              "VO-01 extra tiling to the lobby")
        cls.Line = cls.env['construction.boq.line']

    @classmethod
    def _request(cls, project, type_xmlid, description, company=None,
                 submit=True):
        request = cls.env['construction.request'].create({
            'request_type_id': cls.env.ref('construction_requests.' + type_xmlid).id,
            'project_id': project.id,
            'company_id': (company or cls.company).id,
            'description': description,
            'amount': 4000.0,
        })
        if submit:
            request.action_submit()
        return request

    def _add_variations(self, user=None):
        return self.boq.with_user(user or self.manager).action_add_variation_items()

    def _vo_item(self, action, **vals):
        return self.Line.with_user(self.manager).with_context(
            action['context']).create({
                'name': "Porcelain tiling 600 x 600", 'code': 'VO1.01',
                'quantity': 40.0, 'unit_price': 100.0,
                'vo_request_id': self.vo.id, **vals})

    def test_a_variation_is_priced_on_the_approved_bill(self):
        self.assertTrue(self.vo.name, "the VO request is numbered")
        self.assertEqual(self.vo.state, 'pe_review')
        before = self.boq.amount_total
        action = self._add_variations()
        section = self.boq.section_ids.filtered('is_variation')
        self.assertEqual(len(section), 1)
        self.assertEqual(section.name, "Variations")
        self.assertEqual(action['domain'], [('section_id', '=', section.id)])
        self.assertEqual(action['context']['default_section_id'], section.id)
        self.assertEqual(
            action['views'][0][0],
            self.env.ref('construction_boq.view_construction_boq_line_variation_list').id)

        item = self._vo_item(action)
        self.assertEqual(item.section_id, section)
        self.assertTrue(item.is_variation)
        self.assertEqual(item.state, 'approved')
        self.assertEqual(item.vo_state, 'pe_review')
        self.assertEqual(self.boq.state, 'approved')
        # a pending order is not money yet; approved, its item is in the bill
        self.assertEqual(self.boq.amount_total, before)
        self.vo.write({'state': 'approved'})
        self.assertEqual(self.boq.amount_total, before + 4000.0)
        # pressed again: the same Variations bill, not a second one
        self._add_variations()
        self.assertEqual(len(self.boq.section_ids.filtered('is_variation')), 1)
        self.assertEqual(
            self.Line.search([('boq_id', '=', self.boq.id),
                              ('is_variation', '=', True)]),
            item)

    def test_a_pending_variation_is_not_in_the_bill_total(self):
        before = self.boq.amount_total
        before_cost = self.boq.amount_cost
        item = self._vo_item(self._add_variations(), cost_unit=70.0)
        section = item.section_id
        self.assertEqual(item.amount, 4000.0)
        self.assertEqual(self.vo.state, 'pe_review')
        self.assertEqual(section.amount_total, 0.0)
        self.assertEqual(section.amount_cost, 0.0)
        self.assertEqual(section.line_count, 1, "the item is still counted")
        self.assertEqual(self.boq.amount_total, before)
        self.assertEqual(self.boq.amount_cost, before_cost)
        # the order is approved: the item joins the total
        self.vo.write({'state': 'approved'})
        self.assertEqual(section.amount_total, 4000.0)
        self.assertEqual(section.amount_cost, 40.0 * 70.0)
        self.assertEqual(self.boq.amount_total, before + 4000.0)
        self.assertEqual(self.boq.amount_cost, before_cost + 2800.0)
        # an ordinary item of the bill always counts
        self.assertEqual(before, 900.0 * 60.0)

    def test_a_rejected_variation_stays_out_of_the_bill_total(self):
        before = self.boq.amount_total
        item = self._vo_item(self._add_variations())
        self.vo.write({'state': 'rejected', 'rejection_reason': "Not agreed"})
        self.assertEqual(item.vo_state, 'rejected')
        self.assertEqual(item.section_id.amount_total, 0.0)
        self.assertEqual(self.boq.amount_total, before)

    def test_each_variation_item_names_a_vo_of_its_project(self):
        action = self._add_variations()
        with self.assertRaises(ValidationError):
            self._vo_item(action, vo_request_id=False)
        other_vo = self._request(self.other_project, 'request_type_vo',
                                 "VO-02 of another job")
        with self.assertRaises(ValidationError):
            self._vo_item(action, vo_request_id=other_vo.id)
        # another kind of request on the same project, left a draft: its
        # submit belongs to the payroll bridge and asks for a notice period
        not_a_vo = self._request(self.project, 'request_type_res',
                                 "Notice of resigning", submit=False)
        with self.assertRaises(ValidationError):
            self._vo_item(action, vo_request_id=not_a_vo.id)
        # a heading in the Variations bill names none
        heading = self.Line.with_context(action['context']).create({
            'name': "VO-01 Lobby", 'display_type': 'line_section'})
        self.assertTrue(heading.is_variation)

    def test_only_the_approved_bill_takes_variations(self):
        draft = self.boq.copy({'state': 'draft'})
        with self.assertRaises(UserError):
            draft.with_user(self.manager).action_add_variation_items()
        # a site engineer prices nothing
        with self.assertRaises(AccessError):
            self._add_variations(self.engineer)
        self.assertFalse(self.boq.section_ids.filtered('is_variation'))

    def test_the_manager_edits_only_the_budget_of_the_approved_bill(self):
        item = self.boq.line_ids.filtered(lambda l: l.code == '3.01')
        item.with_user(self.manager).write({'cost_unit': 40.0})
        self.assertEqual(item.cost_unit, 40.0)
        with self.assertRaises(UserError):
            item.with_user(self.manager).write({'quantity': 950.0})
        self.assertEqual(item.quantity, 900.0)

    def test_a_revision_is_refused_when_a_module_says_so(self):
        Boq = type(self.env['construction.boq'])
        with patch.object(Boq, '_construction_revision_blockers',
                          lambda boq: ["its project has approved measurements"]):
            with self.assertRaisesRegex(UserError, "approved measurements"):
                self.boq.with_user(self.manager).action_new_revision()
        self.assertEqual(
            self.env['construction.boq'].search_count(
                [('project_id', '=', self.project.id)]), 1)
        # nothing blocks it here: the revision carries the Variations bill
        self._vo_item(self._add_variations())
        action = self.boq.with_user(self.manager).action_new_revision()
        revision = self.env['construction.boq'].browse(action['res_id'])
        self.assertEqual(revision.revision, 1)
        copied = revision.line_ids.filtered('is_variation')
        self.assertEqual(copied.vo_request_id, self.vo)
        self.assertTrue(copied.section_id.is_variation)

    def test_a_company_keeps_its_variations_to_itself(self):
        self._vo_item(self._add_variations())
        self.assertFalse(self.Line.with_user(self.reader_b).search(
            [('is_variation', '=', True)]))
        # a VO filed under another company cannot price this company's item
        foreign_vo = self._request(self.project, 'request_type_vo',
                                   "VO-03 filed elsewhere",
                                   company=self.company_b)
        with self.assertRaises(UserError):  # check_company, or the VO check
            self._vo_item(self._add_variations(),
                          vo_request_id=foreign_vo.id)
