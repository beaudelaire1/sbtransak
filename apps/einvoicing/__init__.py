"""Facturation électronique : XML CII (EN 16931), PDF Factur-X, journal de cycle de vie, plateformes agréées.

Module de bas niveau : il ne dépend que de `core`. La facturation (`billing`) lui transmet un document
figé (`domain.document.EInvoice`) et reçoit en retour le PDF Factur-X à sceller.
Repris et adapté du module `einvoicing` du studio (voir DECISIONS.md, 2026-12-12).
"""
