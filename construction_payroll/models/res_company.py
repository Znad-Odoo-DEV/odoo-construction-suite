# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

import pytz

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    # Short code used in batch / document naming, e.g. ACME.
    construction_company_code = fields.Char(
        string="Payroll Code",
        help="Short company code used in salary batch and document names "
             "(e.g. ACME).",
    )
    # Abbreviation used in the WPS part of the batch name, e.g. ACMELLC.
    construction_company_abbr = fields.Char(
        string="Payroll Abbreviation",
        help="Company abbreviation used in WPS batch names "
             "(e.g. ACMELLC).",
    )
    # Labour payroll cycle start day. The cycle runs from this day of the
    # previous month to (start_day - 1) of the current month (default 21 -> 20).
    construction_payroll_start_day = fields.Integer(
        string="Payroll Start Day",
        default=21,
        help="Day of month the labour payroll cycle starts on. "
             "The cycle runs from this day of the previous month to the day "
             "before it in the current month (e.g. 21 -> 21st to the 20th).",
    )
    # Weekly off / overtime day. Overtime worked on this day is paid at the
    # "off days" rate; a missing record on this day is bridged from the
    # surrounding days instead of counting as absence.
    construction_weekly_off_day = fields.Selection(
        [
            ('0', 'Monday'), ('1', 'Tuesday'), ('2', 'Wednesday'),
            ('3', 'Thursday'), ('4', 'Friday'), ('5', 'Saturday'),
            ('6', 'Sunday'),
        ],
        string="Weekly Off Day", default='4',
        help="Weekly rest day treated as an overtime/off day in attendance.",
    )

    # The journal the salary batch entry is posted in. Deliberately NOT named
    # construction_payroll_journal_id: that name is taken on the expenses side for the
    # purchase journal payroll bills go to, and one field cannot be two
    # journals of two different types.
    #
    # Every account the entry touches lives in construction.expense.type instead, one
    # line per company. Charts of accounts differ between companies, so an
    # account number written into Python would be a different account in each.
    construction_salary_journal_id = fields.Many2one(
        'account.journal', string="Salary Journal", check_company=True,
        domain="[('type', '=', 'general')]",
        help="Journal the salary batch's journal entry is posted in "
             "(typically SLR).",
    )

    # ------------------------------------------------------------------
    # How an overtime hour is priced
    #
    # The hourly rate is the basic wage over a month of days and a day of
    # hours, and overtime is that rate times a premium: a quarter more on a
    # normal day, half as much again on the weekly off day and public
    # holidays. That is the UAE labour law and it is what this payroll has
    # always done.
    #
    # They are company settings rather than employee columns because they do
    # not vary per employee. Kept as fields rather than constants because 30 and 8 are a working
    # month and a working day, and those are facts about a company.
    # ------------------------------------------------------------------
    construction_ot_days_per_month = fields.Float(
        string="Payroll Days per Month", default=30.0,
        help="Days a monthly wage is divided by to reach a daily rate.",
    )
    construction_ot_hours_per_day = fields.Float(
        string="Working Hours per Day", default=8.0,
        help="Hours a daily rate is divided by to reach an hourly rate.",
    )
    construction_ot_factor_regular = fields.Float(
        string="Overtime Factor - Regular Days", default=1.25,
        help="Multiplier on the hourly rate for overtime worked on a normal "
             "working day.",
    )
    construction_ot_factor_off = fields.Float(
        string="Overtime Factor - Off Days", default=1.5,
        help="Multiplier on the hourly rate for overtime worked on the weekly "
             "off day or a public holiday.",
    )

    def _construction_public_holidays(self, date_from, date_last, calendar=None):
        """{local date: name} of the public holidays of this company between
        two dates, both included.

        The source is Odoo's own Public Holidays (resource.calendar.leaves
        with no resource). A holiday with no working calendar applies to every
        calendar of the company; one with a calendar applies to that calendar
        only, so it counts when ``calendar`` is that one. Without a
        ``calendar`` only the holidays of all calendars count. The holiday is
        stored in UTC; its days are read in the time zone of the company's
        working calendar (the UAE time zone, Asia/Dubai, when it has none).

        A day counts when the holiday covers its midday, not when it merely
        touches it. Odoo moves a holiday of one calendar to that calendar's
        time zone when the person who enters it has another one (or none): a
        holiday on the 12th of a UTC+4 calendar entered that way runs from
        20:00 on the 11th to 20:00 on the 12th. Odoo's own time off only feels
        it on the 12th, inside working hours; counting every day it touches
        made it two days here.
        """
        self.ensure_one()
        result = {}
        if not (date_from and date_last) or date_from > date_last:
            return result
        tz = pytz.timezone(
            (calendar and calendar.tz) or self.resource_calendar_id.tz or 'Asia/Dubai')

        def to_utc(day, at):
            return tz.localize(datetime.combine(day, at)).astimezone(pytz.utc).replace(tzinfo=None)

        domain = [
            ('resource_id', '=', False),
            ('time_type', '=', 'leave'),
            ('company_id', '=', self.id),
            ('date_from', '<=', to_utc(date_last, time.max)),
            ('date_to', '>=', to_utc(date_from, time.min)),
        ]
        if calendar:
            domain += ['|', ('calendar_id', '=', False), ('calendar_id', '=', calendar.id)]
        else:
            domain += [('calendar_id', '=', False)]
        # sudo: the payroll groups have no access to the time off records, and
        # the search is narrowed to this company's holidays above.
        for leave in self.env['resource.calendar.leaves'].sudo().search(domain, order='date_from, id'):
            start = pytz.utc.localize(leave.date_from).astimezone(tz)
            end = pytz.utc.localize(leave.date_to).astimezone(tz)
            day = max(start.date(), date_from)
            while day <= min(end.date(), date_last):
                if start <= tz.localize(datetime.combine(day, time(12))) <= end:
                    result.setdefault(day, leave.name or "Public Holiday")
                day += timedelta(days=1)
        return result
