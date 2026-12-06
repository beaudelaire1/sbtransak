"""Gestionnaire de téléversement plafonné (complète `RequestSizeLimitMiddleware`).

Un corps envoyé sans longueur annoncée (transfert par blocs) échappe au contrôle du middleware :
ce gestionnaire interrompt la réception dès qu'un fichier dépasse `MAX_REQUEST_BYTES`.
"""

from django.conf import settings
from django.core.files.uploadhandler import StopUpload, TemporaryFileUploadHandler


class LimitedUploadHandler(TemporaryFileUploadHandler):
    def receive_data_chunk(self, raw_data, start):
        if start + len(raw_data) > settings.MAX_REQUEST_BYTES:
            raise StopUpload(connection_reset=True)
        return super().receive_data_chunk(raw_data, start)
