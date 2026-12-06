# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestConstructionTick(TransactionCase):
    """The Construction Project tick set on a new project is kept. It used to
    be read-only on a new record, so a project made from the form was saved
    with it off."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = cls.env['res.users'].with_context(
            no_reset_password=True).create({
                'name': "Tick Manager",
                'login': 'tick_manager',
                'group_ids': [Command.set([
                    cls.env.ref('base.group_user').id,
                    cls.env.ref('project.group_project_manager').id,
                    cls.env.ref('construction_project.group_project_manager').id])],
            })

    def test_create_from_code_keeps_tick(self):
        Project = self.env['project.project']
        on = Project.create({'name': "Tower A", 'is_construction': True})
        off = Project.create({'name': "Plain job"})
        self.assertTrue(on.is_construction)
        self.assertFalse(off.is_construction)
        on.invalidate_recordset()
        self.assertTrue(on.is_construction)

    def test_create_from_form_keeps_tick(self):
        with Form(self.env['project.project'].with_user(self.manager)) as form:
            form.name = "Tower B"
            form.is_construction = True
        self.assertTrue(form.record.is_construction)

    def test_create_from_form_without_tick_stays_off(self):
        with Form(self.env['project.project'].with_user(self.manager)) as form:
            form.name = "Plain B"
        self.assertFalse(form.record.is_construction)
