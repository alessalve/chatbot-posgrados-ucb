"""Raíz de composición: el único lugar que conoce las implementaciones concretas.

Aquí se decide qué adaptador implementa cada puerto y se inyecta en los casos de
uso. Cambiar PostgreSQL u Ollama por otra tecnología solo cambia este archivo y
el adaptador nuevo. No depende de FastAPI: los scripts de evaluacion/ la usan
sin levantar la API.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta
from time import perf_counter

from app.adaptadores.salida.archivos.disco import AlmacenEnDisco
from app.adaptadores.salida.excel.planillas import PlanillasExcel
from app.adaptadores.salida.correo.consola import CorreoEnConsola
from app.adaptadores.salida.correo.smtp import CorreoSmtp
from app.adaptadores.salida.ollama.clasificador_temas import ClasificadorTemasEmbeddings
from app.adaptadores.salida.ollama.embeddings import BusquedaSemantica
from app.adaptadores.salida.ollama.generador import OllamaAcademico
from app.adaptadores.salida.postgres.academico import AcademicoPostgres
from app.adaptadores.salida.postgres.acceso import UnidadDeTrabajoAccesoPostgres
from app.adaptadores.salida.postgres.archivos import ArchivosPostgres, UnidadDeTrabajoArchivosPostgres
from app.adaptadores.salida.postgres.conexion import Conectar, fabrica_conexiones
from app.adaptadores.salida.postgres.convocatorias import UnidadDeTrabajoConvocatoriasPostgres
from app.adaptadores.salida.postgres.docencia import UnidadDeTrabajoAcademicoPostgres
from app.adaptadores.salida.postgres.pagos import UnidadDeTrabajoPagosPostgres
from app.adaptadores.salida.postgres.procedimientos import UnidadDeTrabajoInscripcionPostgres
from app.adaptadores.salida.postgres.conversaciones import RegistroConversacionesPostgres
from app.adaptadores.salida.postgres.inscripcion import InscripcionPostgres
from app.adaptadores.salida.postgres.interesados import InteresadosPostgres
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from app.adaptadores.salida.postgres.seguimiento import UnidadDeTrabajoInteresadosPostgres
from app.adaptadores.salida.reloj import RelojDelSistema
from app.adaptadores.salida.seguridad.argon2 import HashArgon2
from app.aplicacion.chat.atencion import ServiciosChat
from app.aplicacion.chat.temas import EJEMPLOS_TEMAS
from app.aplicacion.chat.turnos import Turnos
from app.aplicacion.errores import ServicioNoDisponible
from app.aplicacion.panel.acceso import Enlaces, ServiciosAcceso
from app.aplicacion.panel.archivos import ServiciosArchivos, ServiciosQrPago
from app.aplicacion.panel.academico import ServiciosAcademicos, ServiciosDocentes
from app.aplicacion.panel.convocatorias import ServiciosConvocatorias, ServiciosProgramas
from app.aplicacion.panel.enlaces import ServiciosEnlaces
from app.aplicacion.panel.interesados import ServiciosInteresados
from app.aplicacion.panel.planillas import ServiciosPlanillas
from app.aplicacion.panel.inscripcion import (
    ServiciosContactos,
    ServiciosInscripcion,
    ServiciosPerfiles,
    ServiciosTitulacion,
)
from app.aplicacion.panel.pagos import ServiciosDescuentos, ServiciosMediosPago, ServiciosPlanes
from app.aplicacion.panel.intentos import LimiteDeIntentos
from app.aplicacion.panel.puertos import Correo
from app.aplicacion.panel.usuarios import ServiciosUsuarios
from app.configuracion import Configuracion

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ServiciosPanel:
    acceso: ServiciosAcceso
    usuarios: ServiciosUsuarios
    convocatorias: ServiciosConvocatorias
    programas: ServiciosProgramas
    academicos: ServiciosAcademicos
    docentes: ServiciosDocentes
    planes: ServiciosPlanes
    medios_pago: ServiciosMediosPago
    descuentos: ServiciosDescuentos
    inscripcion: ServiciosInscripcion
    titulacion: ServiciosTitulacion
    perfiles: ServiciosPerfiles
    contactos: ServiciosContactos
    archivos: ServiciosArchivos
    qr_pago: ServiciosQrPago
    enlaces: ServiciosEnlaces
    interesados: ServiciosInteresados
    planillas: ServiciosPlanillas


@dataclass(frozen=True)
class Componentes:
    oferta: OfertaPostgres
    archivos: ArchivosPostgres
    inscripcion: InscripcionPostgres
    academico: AcademicoPostgres
    registro: RegistroConversacionesPostgres
    buscador: BusquedaSemantica
    clasificador: ClasificadorTemasEmbeddings
    generador: OllamaAcademico
    chat: ServiciosChat
    panel: ServiciosPanel


def conexiones_de_la_aplicacion(config: Configuracion) -> Conectar:
    # La aplicación usa su propio usuario, sin permisos para cambiar el esquema ni
    # borrar datos; mientras no esté configurado, usa el dueño del esquema.
    usar_app = bool(config.postgres_usuario_app and config.postgres_contrasena_app)
    return fabrica_conexiones(
        config.postgres_host,
        config.postgres_puerto,
        config.postgres_base,
        config.postgres_usuario_app if usar_app else config.postgres_usuario,
        config.postgres_contrasena_app if usar_app else config.postgres_contrasena,
    )


def construir(config: Configuracion) -> Componentes:
    conectar = conexiones_de_la_aplicacion(config)
    oferta = OfertaPostgres(conectar, f"{config.url_publica}/archivos")
    inscripcion = InscripcionPostgres(conectar, f"{config.url_publica}/archivos")
    academico = AcademicoPostgres(conectar)
    registro = RegistroConversacionesPostgres(conectar)
    buscador = BusquedaSemantica(
        config.ollama_url, config.ollama_modelo_embeddings, keep_alive=config.ollama_keep_alive
    )
    generador = OllamaAcademico(
        config.ollama_url,
        config.ollama_modelo,
        num_ctx=config.ollama_num_ctx,
        keep_alive=config.ollama_keep_alive,
        generaciones_simultaneas=config.generaciones_simultaneas,
        espera_maxima=config.espera_maxima,
    )
    clasificador = ClasificadorTemasEmbeddings(buscador.vectorizar, EJEMPLOS_TEMAS)

    chat = ServiciosChat(
        registro=registro,
        oferta=oferta,
        inscripcion=inscripcion,
        academico=academico,
        clasificador=clasificador,
        buscador=buscador,
        generador=generador,
        interesados=InteresadosPostgres(conectar),
        umbral_tema=config.umbral_tema,
        umbral_similitud=config.umbral_similitud,
        maximo_fichas=config.maximo_fichas,
        turnos=Turnos(config.maximo_simultaneos, config.espera_maxima),
    )
    return Componentes(
        oferta, ArchivosPostgres(conectar), inscripcion, academico, registro, buscador, clasificador, generador, chat,
        construir_panel(config, conectar),
    )


# Límites de intentos (sección 4 del plan del panel). Por IP se permiten más que por
# correo: en una oficina varias personas salen a internet con la misma IP.
VENTANA_DE_INTENTOS = timedelta(minutes=15)


def construir_correo(config: Configuracion) -> Correo:
    if config.smtp_servidor:
        return CorreoSmtp(config.smtp_servidor, config.smtp_puerto, config.smtp_usuario,
                          config.smtp_contrasena, config.smtp_remitente or config.smtp_usuario)
    if config.url_publica.startswith("https://"):
        logger.warning("Falta SMTP_SERVIDOR: los enlaces de activación se escriben en la consola.")
    return CorreoEnConsola()


def construir_panel(config: Configuracion, conectar: Conectar) -> ServiciosPanel:
    reloj = RelojDelSistema()
    enlaces = Enlaces(construir_correo(config), reloj, config.url_publica)

    def nueva_unidad() -> UnidadDeTrabajoAccesoPostgres:
        return UnidadDeTrabajoAccesoPostgres(conectar)

    acceso = ServiciosAcceso(
        nueva_unidad,
        HashArgon2(),
        reloj,
        enlaces,
        intentos_por_correo=LimiteDeIntentos(reloj, 5, VENTANA_DE_INTENTOS),
        intentos_por_ip=LimiteDeIntentos(reloj, 20, VENTANA_DE_INTENTOS),
        pedidos_de_restablecimiento=LimiteDeIntentos(reloj, 3, VENTANA_DE_INTENTOS),
    )
    usuarios = ServiciosUsuarios(nueva_unidad, enlaces, reloj, config.panel_dominios_correo)

    def nueva_unidad_convocatorias() -> UnidadDeTrabajoConvocatoriasPostgres:
        return UnidadDeTrabajoConvocatoriasPostgres(conectar)

    def nueva_unidad_academico() -> UnidadDeTrabajoAcademicoPostgres:
        return UnidadDeTrabajoAcademicoPostgres(conectar)

    def nueva_unidad_pagos() -> UnidadDeTrabajoPagosPostgres:
        return UnidadDeTrabajoPagosPostgres(conectar)

    def nueva_unidad_inscripcion() -> UnidadDeTrabajoInscripcionPostgres:
        return UnidadDeTrabajoInscripcionPostgres(conectar)

    def nueva_unidad_archivos() -> UnidadDeTrabajoArchivosPostgres:
        return UnidadDeTrabajoArchivosPostgres(conectar)

    def nueva_unidad_interesados() -> UnidadDeTrabajoInteresadosPostgres:
        return UnidadDeTrabajoInteresadosPostgres(conectar)

    almacen = AlmacenEnDisco(config.almacenamiento)
    maximo = config.archivos_tamano_maximo

    return ServiciosPanel(acceso, usuarios, ServiciosConvocatorias(nueva_unidad_convocatorias),
                          ServiciosProgramas(nueva_unidad_convocatorias),
                          ServiciosAcademicos(nueva_unidad_academico), ServiciosDocentes(nueva_unidad_academico),
                          ServiciosPlanes(nueva_unidad_pagos), ServiciosMediosPago(nueva_unidad_pagos),
                          ServiciosDescuentos(nueva_unidad_pagos),
                          ServiciosInscripcion(nueva_unidad_inscripcion), ServiciosTitulacion(nueva_unidad_inscripcion),
                          ServiciosPerfiles(nueva_unidad_inscripcion), ServiciosContactos(nueva_unidad_inscripcion),
                          ServiciosArchivos(nueva_unidad_archivos, almacen, maximo),
                          ServiciosQrPago(nueva_unidad_archivos, almacen, maximo),
                          ServiciosEnlaces(nueva_unidad_archivos),
                          ServiciosInteresados(nueva_unidad_interesados, reloj),
                          ServiciosPlanillas(nueva_unidad_interesados, PlanillasExcel(), almacen, reloj))


def precalentar(componentes: Componentes) -> None:
    """Deja todo listo antes del primer mensaje: Qwen cargado, EmbeddingGemma cargado
    y los vectores de las frases de ejemplo y de los módulos ya calculados.

    El orden importa: en una GPU de 4 GB, cargar Qwen desplaza a EmbeddingGemma; si se
    carga Qwen primero, EmbeddingGemma entra después en el espacio que queda y ambos
    permanecen cargados.
    """
    inicio = perf_counter()
    componentes.generador.precalentar()
    try:
        componentes.clasificador.precalentar()
        for vigente in componentes.oferta.listar_vigentes():
            componentes.buscador.precalentar(componentes.academico.listar_modulos(vigente.id))
    except ServicioNoDisponible as error:
        logger.warning("Precalentamiento incompleto: %s", error)
        return
    logger.info("Modelos y vectores listos en %.1f s", perf_counter() - inicio)
