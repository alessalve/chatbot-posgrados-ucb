"""Errores de dominio: lo que el negocio rechaza, con un mensaje para la persona.

Los lanzan las entidades (una regla) y los casos de uso del panel (un permiso, un
registro que no existe, una edición simultánea). Ninguna capa interna sabe de
códigos HTTP: el adaptador del panel los traduce en un solo lugar
(app/adaptadores/entrada/panel/errores.py).
"""


class ErrorDeDominio(Exception):
    """Base de los errores de negocio. `mensaje` se muestra tal cual en el panel."""

    def __init__(self, mensaje: str):
        super().__init__(mensaje)
        self.mensaje = mensaje


class ReglaIncumplida(ErrorDeDominio):
    """Los datos no cumplen una regla del negocio.
    Ejemplo: la fecha de fin es anterior a la de inicio."""


class PermisoDenegado(ErrorDeDominio):
    """El rol de la persona no tiene el permiso que exige la operación."""


class NoEncontrado(ErrorDeDominio):
    """El registro no existe o está fuera del alcance de la persona.

    Se usa lo mismo en los dos casos para no revelar que existe un programa que la
    persona no puede ver."""


class CredencialesInvalidas(ErrorDeDominio):
    """Correo o contraseña incorrectos. El mensaje es el mismo si el correo no existe,
    para no revelar quién tiene cuenta."""

    def __init__(self) -> None:
        super().__init__("El correo o la contraseña no son correctos.")


class DemasiadosIntentos(ErrorDeDominio):
    """Se superó el límite de intentos fallidos; hay que esperar."""


class ConflictoDeRevision(ErrorDeDominio):
    """Otra persona guardó cambios desde que se abrió el formulario (control de
    concurrencia optimista con la columna `revision`)."""

    def __init__(self, mensaje: str = "Otra persona modificó este registro mientras lo editabas. "
                                      "Recarga la página para ver los cambios."):
        super().__init__(mensaje)
