"""Núcleo del sistema de cámaras trampa."""

# Usar los certificados de seguridad del sistema operativo (Windows/Mac) para las
# conexiones HTTPS (descarga de modelos, Dropbox). Sin esto, el programa empaquetado
# falla con "CERTIFICATE_VERIFY_FAILED", sobre todo en redes institucionales que
# inspeccionan el tráfico con un certificado propio.
try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # pragma: no cover
    try:
        import os

        import certifi

        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
        os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
    except Exception:
        pass
