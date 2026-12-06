# -*- coding: utf-8 -*-
"""The daily "defects liability period ended" scheduled action is gone with
the method it called. Its record is noupdate, so the upgrade would keep it and
it would fail every day; it is deleted here."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    cron = env.ref('construction_project.ir_cron_construction_dlp_ended',
                   raise_if_not_found=False)
    if cron:
        cron.unlink()
