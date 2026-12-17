# -*- coding: utf-8 -*-
from odoo import fields, models


class ResourceCalendar(models.Model):
    _inherit = 'resource.calendar'

    construction_night_shift = fields.Boolean(
        string="Night Shift",
        help="Construction Attendance: the shift starts in the evening and ends the next "
             "morning (for example 18:00 to 04:00). For an employee on this "
             "schedule, or a worker punching on a machine of a project whose Site "
             "Working Hours are this schedule, a punch before noon belongs to "
             "the day before, so the night is one attendance line. Late arrival "
             "and early leave are measured from the evening start to the end "
             "the next morning. A night may be written on the day it starts "
             "(for example 20:00-24:00 and 01:00-05:00 on the same weekday, the "
             "break 00:00-01:00 left out), so that Odoo counts one working day per night "
             "and the weekly day off has no rows.")
