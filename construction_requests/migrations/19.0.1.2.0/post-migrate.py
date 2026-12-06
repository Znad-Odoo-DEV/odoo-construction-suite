# -*- coding: utf-8 -*-
"""Material, inspection, certificate and leave requests are no longer raised
here, nor the four submittal and clearance kinds. Their request types are
noupdate data, so the update leaves them in the database; they are archived
here, so that nobody raises a new request of a retired kind. Nothing is
deleted: the requests of those kinds stay, and so do the types they point at.
"""
from odoo import SUPERUSER_ID, api

RETIRED = ('mr', 'ir', 'sc', 'ec', 'alr', 'elr', 'icr', 'msr', 'pqs', 'sds')


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    types = env['construction.request.type']
    for code in RETIRED:
        types |= env.ref('construction_requests.request_type_%s' % code,
                         raise_if_not_found=False) or types.browse()
    types.filtered('active').write({'active': False})
