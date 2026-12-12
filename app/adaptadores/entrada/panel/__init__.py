"""Adaptador de entrada del panel administrativo.

Igual que el chat web, solo traduce HTTP en llamadas a casos de uso: las reglas
están en el dominio y los permisos se comprueban en la aplicación.
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.adaptadores.entrada.panel.errores import registrar_errores
from app.adaptadores.entrada.panel.rutas.acceso import crear_router_acceso
from app.adaptadores.entrada.panel.rutas.archivos import crear_router_archivos
from app.adaptadores.entrada.panel.rutas.academico import crear_router_academico
from app.adaptadores.entrada.panel.rutas.convocatorias import crear_router_convocatorias
from app.adaptadores.entrada.panel.rutas.inscripcion import crear_router_inscripcion
from app.adaptadores.entrada.panel.rutas.interesados import crear_router_interesados
from app.adaptadores.entrada.panel.rutas.pagos import crear_router_pagos
from app.adaptadores.entrada.panel.rutas.usuarios import crear_router_usuarios
from app.adaptadores.entrada.panel.seguridad import CabecerasDelPanel, LimiteDeCuerpo
from app.adaptadores.entrada.panel.sesion import Autenticacion, CookiesDelPanel, ProteccionCsrf
from app.adaptadores.entrada.panel.vistas import Vistas
from app.aplicacion.panel.academico import ServiciosAcademicos, ServiciosDocentes
from app.aplicacion.panel.acceso import ServiciosAcceso
from app.aplicacion.panel.archivos import ServiciosArchivos, ServiciosQrPago
from app.aplicacion.panel.convocatorias import ServiciosConvocatorias, ServiciosProgramas
from app.aplicacion.panel.enlaces import ServiciosEnlaces
from app.aplicacion.panel.inscripcion import (
    ServiciosContactos,
    ServiciosInscripcion,
    ServiciosPerfiles,
    ServiciosTitulacion,
)
from app.aplicacion.panel.interesados import ServiciosInteresados
from app.aplicacion.panel.pagos import ServiciosDescuentos, ServiciosMediosPago, ServiciosPlanes
from app.aplicacion.panel.planillas import ServiciosPlanillas
from app.aplicacion.panel.usuarios import ServiciosUsuarios

CARPETA_ESTATICOS = Path(__file__).resolve().parent / "estaticos"
# Margen sobre el tamaño máximo de un archivo para los demás campos de un formulario.
MARGEN_FORMULARIO = 64 * 1024


def instalar_panel(aplicacion: FastAPI, *, acceso: ServiciosAcceso, usuarios: ServiciosUsuarios,
                   convocatorias: ServiciosConvocatorias, programas: ServiciosProgramas,
                   academicos: ServiciosAcademicos, docentes: ServiciosDocentes,
                   planes: ServiciosPlanes, medios_pago: ServiciosMediosPago, descuentos: ServiciosDescuentos,
                   inscripcion: ServiciosInscripcion, titulacion: ServiciosTitulacion, perfiles: ServiciosPerfiles,
                   contactos: ServiciosContactos, archivos: ServiciosArchivos, qr_pago: ServiciosQrPago,
                   enlaces: ServiciosEnlaces, interesados: ServiciosInteresados, planillas: ServiciosPlanillas,
                   cookies_seguras: bool) -> None:
    """Agrega al backend las rutas, los estáticos, las cabeceras y los errores del panel.

    `cookies_seguras` es True cuando el sitio se publica con HTTPS."""
    cookies = CookiesDelPanel(cookies_seguras)
    vistas = Vistas(ProteccionCsrf(cookies))
    autenticacion = Autenticacion(acceso, cookies)
    aplicacion.add_middleware(CabecerasDelPanel)
    aplicacion.add_middleware(LimiteDeCuerpo, maximo=archivos.tamano_maximo + MARGEN_FORMULARIO)
    registrar_errores(aplicacion, vistas)
    aplicacion.mount(
        "/panel/estaticos", StaticFiles(directory=CARPETA_ESTATICOS), name="panel_estaticos"
    )
    aplicacion.include_router(crear_router_acceso(vistas, acceso, autenticacion))
    aplicacion.include_router(crear_router_usuarios(vistas, usuarios, autenticacion))
    aplicacion.include_router(crear_router_convocatorias(vistas, convocatorias, programas, autenticacion))
    aplicacion.include_router(crear_router_academico(vistas, academicos, docentes, autenticacion))
    # Antes que pagos: «/panel/medios-pago/qr» debe ganarle a «/panel/medios-pago/{medio_id}».
    aplicacion.include_router(crear_router_archivos(vistas, archivos, qr_pago, enlaces, autenticacion))
    aplicacion.include_router(crear_router_pagos(vistas, planes, medios_pago, descuentos, autenticacion))
    aplicacion.include_router(crear_router_inscripcion(vistas, inscripcion, titulacion, perfiles, contactos,
                                                       autenticacion))
    aplicacion.include_router(crear_router_interesados(vistas, interesados, planillas, autenticacion))
