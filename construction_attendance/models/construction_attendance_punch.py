# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ConstructionAttendancePunch(models.Model):
    """A raw punch, as a machine recorded it.

    Two sources write it, both as superuser, and nobody edits it by hand:

    * the ADMS controller, for a machine that sends straight to Odoo;
    * the BioCloud sync , for every punch BioCloud returns, the
      badges that match nobody included.

    It is the record of what the machine said: it lets a resent batch be
    recognised, shows on which machine each punch of a day was made, keeps the
    badges that belong to nobody visible, and keeps the punches a machine made
    with a wrong clock (Wrong Clock: a date before the configured year or in
    the future), which belong to no day. The ADMS punches are merged into the
    daily lines; the BioCloud ones are the log of what the sync read, the line
    itself still follows BioCloud.
    """
    _name = "construction.attendance.punch"
    _description = "Construction Attendance Device Punch"
    _order = "punch_time desc, id desc"

    # See the note in construction_attendance.py: one spelling per series.
    if hasattr(models, 'Constraint'):
        _unique_punch = models.Constraint(
            'UNIQUE(serial, badge, punch_time)',
            'This punch is already stored.',
        )
    else:
        _sql_constraints = [(
            'unique_punch',
            'UNIQUE(serial, badge, punch_time)',
            'This punch is already stored.',
        )]

    machine_id = fields.Many2one(
        'construction.attendance.machine', string="Machine", ondelete='set null',
        readonly=True, index=True)
    serial = fields.Char(string="Machine ID", required=True, index=True, readonly=True)
    badge = fields.Char(string="Badge", required=True, readonly=True)
    punch_time = fields.Datetime(
        string="Punch Time", required=True, readonly=True, index=True,
        help="Stored in UTC like every date and time in Odoo; the list shows it "
             "in your time zone. For a Wrong Clock punch it is the machine's own "
             "wrong time.")
    local_date = fields.Date(
        string="Local Date", index=True, readonly=True,
        help="The day of the punch in the site's time zone. Empty for a Wrong "
             "Clock punch: its real day is not known.")
    status = fields.Char(string="Status", readonly=True,
                         help="The punch state the machine reported (check in, check out...).")
    verify = fields.Char(string="Verify", readonly=True,
                         help="How the machine verified the person (fingerprint, card, face...).")
    employee_id = fields.Many2one(
        'hr.employee', string="Employee", index=True, readonly=True,
        ondelete='set null',
        help="Matched by the badge number; archived employees are matched too. "
             "Empty when the badge belongs to nobody.")
    remote_ip = fields.Char(string="IP Address", readonly=True)

    source = fields.Selection(
        [('adms', "Machine to Odoo (ADMS)"), ('biocloud', "BioCloud")],
        string="Source", required=True, default='adms', readonly=True, index=True,
        help="ADMS: the machine sent it straight to Odoo. BioCloud: the BioCloud "
             "sync read it.")
    biocloud_id = fields.Integer(
        string="BioCloud ID", readonly=True, index=True, copy=False,
        help="BioCloud's own number for the punch. It grows in the order BioCloud "
             "received the punches, which is how a Wrong Clock punch is placed "
             "between the machine's correct punches.")
    device_alias = fields.Char(
        string="Machine Name", readonly=True,
        help="The machine's name in BioCloud (SITE_A_1, SITE_B_2...).")
    bio_name = fields.Char(
        string="Name on the Machine", readonly=True,
        help="The name BioCloud holds for this badge. For a badge that matches "
             "no employee it is the only hint of who it is.")
    clock_error = fields.Boolean(
        string="Wrong Clock", readonly=True, index=True,
        help="The machine's clock was wrong when it took this punch (a date "
             "before the year set in Settings > Construction Attendance, or in the "
             "future), usually after a power cut reset it. The punch is on no "
             "day; correct the employee's line by hand. Made After / Made Before "
             "tell between which correct punches of the machine it was taken.")
    made_after = fields.Datetime(
        string="Made After", compute='_compute_made_window', compute_sudo=True,
        help="Wrong Clock: the machine's last correct-clock punch before this "
             "one in the order BioCloud received them. A machine sends its "
             "punches in the order it took them, so this one was taken after it.")
    made_before = fields.Datetime(
        string="Made Before", compute='_compute_made_window', compute_sudo=True,
        help="Wrong Clock: the machine's first correct-clock punch after this "
             "one in the order BioCloud received them, so this one was taken "
             "before it.")

    @api.depends('clock_error', 'biocloud_id', 'serial')
    def _compute_made_window(self):
        for punch in self:
            punch.made_after = punch.made_before = False
            if not (punch.clock_error and punch.biocloud_id):
                continue
            after, before = punch._construction_made_window(
                punch.serial, punch.biocloud_id, punch.biocloud_id)
            punch.made_after, punch.made_before = after, before

    @api.model
    def _construction_made_window(self, serial, first_id, last_id):
        """The punch times (naive UTC) of the machine's correct-clock punches
        BioCloud received just before ``first_id`` and just after ``last_id``;
        False where none is stored."""
        base = [('serial', '=', serial), ('source', '=', 'biocloud'),
                ('clock_error', '=', False), ('biocloud_id', '>', 0)]
        before = self.sudo().search(base + [('biocloud_id', '<', first_id)],
                                    order='biocloud_id desc', limit=1)
        after = self.sudo().search(base + [('biocloud_id', '>', last_id)],
                                   order='biocloud_id asc', limit=1)
        return before.punch_time or False, after.punch_time or False
