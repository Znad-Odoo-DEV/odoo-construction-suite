# -*- coding: utf-8 -*-
{
    'name': "Construction Requests / Subcontracts",
    'summary': "Site payment certificates: what a subcontractor claims, against what",
    'description': """
Construction Requests / Subcontracts
====================================

A site payment certificate is a request of type SPC, and what it claims is
quantities against the sectors of a subcontract. It adds certificate lines and
sector claims to a request, and answers how much of each sector has actually
been certified.

A line can release retention held on earlier certificates. Like the advance it
is money, not work: it is left out of the work done and of the retention, the
advance recovery and the progress gross-up worked out from it, counts for
nothing against its sector, and is added to the sub total, VAT and all.

Materials the company issues to a subcontractor from a site store are deducted
on his certificate, next to the penalty, at what the issue cost; the issue is
marked on its picking and remembered on the certificate that deducted it.

A certificate recovers the advance at the contract's rate and never more
than is left of it: what the approved certificates drew (or, when none draws
it, the advance agreed on the contract), less what the approved ones took
back. Once approved it keeps what it recovered. A certificate releases no
more retention than the approved ones still hold, and one claiming past its
sectors' quantities is approved by the project's manager or a subcontracts
administrator only, which its chatter records, as is one taking a rate
only contract past its Agreed Ceiling (noted on submit, refused on
approval to anyone else). Approving a certificate
locks its figures (Figures as Certified), so terms edited on the contract
later never move a certificate away from its bill; certificates approved
before this version are locked on upgrade. The contract shows the
advance drawn, recovered and still to recover, and the retention held,
released and still to release.

auto_install, so it appears by itself when both sides are there.
""",
    'author': 'Znad-Odoo-DEV',
    'website': 'https://github.com/Znad-Odoo-DEV/odoo-construction-suite',
    'category': 'Services/Project',
    'version': '19.0.1.2.0',
    'license': 'LGPL-3',
    'depends': ['construction_requests', 'construction_subcontract', 'stock_account'],
    'data': [
        'security/ir.model.access.csv',
        'security/construction_requests_subcontract_security.xml',
        'views/construction_request_views.xml',
        'views/construction_subcontract_views.xml',
        'report/construction_request_certificate_paperformat.xml',
        'report/construction_request_certificate_report.xml',
    ],
    'auto_install': True,
    'installable': True,
}
