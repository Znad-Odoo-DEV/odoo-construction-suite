# -*- coding: utf-8 -*-
from odoo import models, fields, api


class ConstructionAttendanceMachine(models.Model):
    """Configuration for biometric attendance devices.

    Each record maps a physical
    machine (identified by its serial number) to a project so the mapping can
    be managed from the UI and extended without touching the code.
    """
    _name = "construction.attendance.machine"
    _description = "Attendance Machine"
    _order = "machine_id"

    machine_id = fields.Char(
        string="Machine ID",
        required=True,
        index=True,
        help="Device serial number as reported by BioCloud "
             "(e.g. ABC1234567890).",
    )
    project_id = fields.Many2one(
        'project.project',
        string="Project",
        help="Project the punches from this machine belong to.",
    )
    active = fields.Boolean(default=True)
    note = fields.Text(string="Notes")

    # See the note in construction_attendance.py: one spelling per series, same
    # resulting constraint, construction_attendance_machine_unique_machine_id.
    if hasattr(models, 'Constraint'):
        _unique_machine_id = models.Constraint(
            'unique(machine_id)',
            'A machine with this ID already exists!',
        )
    else:
        _sql_constraints = [(
            'unique_machine_id',
            'unique(machine_id)',
            'A machine with this ID already exists!',
        )]

    @api.model
    def get_machine_project_map(self):
        """Return ``{machine_id: project_id}`` for all active machines.

        Built with a single query so callers can resolve a project without
        searching the database once per attendance line.
        """
        return {
            machine.machine_id: machine.project_id.id
            for machine in self.search([])
            if machine.project_id
        }
