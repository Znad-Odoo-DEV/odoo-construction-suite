# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestZoneCompany(TransactionCase):
    """A project the group shares carries no company, and nor do its zones:
    the users of every company read them. A company's own project keeps its
    zones to that company."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company_b = cls.env['res.company'].create({
            'name': "Northwind Builders",
            'currency_id': cls.company.currency_id.id,
        })

        def reader(login, company):
            return cls.env['res.users'].with_context(
                no_reset_password=True).create({
                    'name': login.replace('_', ' ').title(),
                    'login': login,
                    'company_id': company.id,
                    'company_ids': [Command.set(company.ids)],
                    'group_ids': [Command.set([
                        cls.env.ref('base.group_user').id,
                        cls.env.ref('construction_project.group_project_reader').id])],
                })
        cls.reader_a = reader('zone_reader_a', cls.company)
        cls.reader_b = reader('zone_reader_b', cls.company_b)

        def project(name, company):
            return cls.env['project.project'].sudo().create({
                'name': name,
                'is_construction': True,
                'company_id': company.id if company else False,
                'construction_zone_ids': [Command.create({'name': f"{name} - Level {n}"})
                                 for n in (1, 2)],
            })
        cls.shared = project("Harbour Tower", False)
        cls.own_b = project("Northwind Depot", cls.company_b)

    def test_the_zones_of_a_shared_project_are_read_by_every_company(self):
        self.assertFalse(self.shared.construction_zone_ids.company_id)
        for user in (self.reader_a, self.reader_b):
            with self.subTest(user=user.login):
                zones = self.env['construction.project.zone'].with_user(user).search(
                    [('project_id', '=', self.shared.id)])
                self.assertEqual(zones, self.shared.construction_zone_ids)
                self.assertEqual(sorted(zones.mapped('name')),
                                 ["Harbour Tower - Level 1", "Harbour Tower - Level 2"])

    def test_the_zones_of_a_company_project_stay_with_it(self):
        Zone = self.env['construction.project.zone']
        self.assertFalse(Zone.with_user(self.reader_a).search(
            [('project_id', '=', self.own_b.id)]))
        with self.assertRaises(AccessError):
            self.own_b.construction_zone_ids.with_user(self.reader_a).mapped('name')
        self.assertEqual(
            Zone.with_user(self.reader_b).search([('project_id', '=', self.own_b.id)]),
            self.own_b.construction_zone_ids)
