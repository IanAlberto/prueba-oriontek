"""Errores de negocio con un formato único: {"error": {"code": ..., "message": ...}}.

El código es estable, para que lo verifiquen las pruebas; el mensaje es para la persona.
"""


class ErrorApi(Exception):
    def __init__(self, estado_http: int, codigo: str, mensaje: str) -> None:
        super().__init__(mensaje)
        self.estado_http = estado_http
        self.codigo = codigo
        self.mensaje = mensaje

    def cuerpo(self) -> dict:
        return {"error": {"code": self.codigo, "message": self.mensaje}}
